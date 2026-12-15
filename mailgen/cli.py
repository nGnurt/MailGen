import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from .auth import hash_password
from .config import Settings
from .db import Database
from .sql_pg import is_postgres_url
from .mailtm import MailTmError
from .service import MailService, NoDomainAvailable
from .users_api import PASSWORD_MIN


def _upsert_user(svc: MailService, args) -> int:
    password = os.environ.get("MAILGEN_PASSWORD") or getpass.getpass("Mật khẩu: ")
    if len(password) < PASSWORD_MIN:
        print(f"Mật khẩu tối thiểu {PASSWORD_MIN} ký tự", file=sys.stderr)
        return 1
    username = args.username.strip().lower()
    row = svc.db.find_login(username)
    if row:
        svc.db.set_password(row["id"], hash_password(password))
        svc.db.update_user(row["id"], role=args.role, active=True)
        print(f"Đã cập nhật {username} ({args.role})")
    else:
        svc.db.create_user(username, args.name or username, "", args.role, hash_password(password))
        print(f"Đã tạo {username} ({args.role})")
    return 0


def _import_sqlite(svc: MailService, file: str) -> int:
    if not Path(file).is_file():
        print(f"Không thấy file {file}", file=sys.stderr)
        return 1
    if not is_postgres_url(svc.settings.database) and Path(file).resolve() == Path(svc.settings.database).resolve():
        print("Nguồn và đích là cùng một file: hãy đặt DATABASE_URL trỏ tới Supabase", file=sys.stderr)
        return 1
    source = Database(file)
    for table, n in svc.db.import_from(source).items():
        print(f"{table}\t{n} dòng")
    print("Xong. Dòng đã có sẵn ở đích được giữ nguyên.")
    return 0


def main(argv=None, service: MailService | None = None) -> int:
    p = argparse.ArgumentParser(prog="mailgen", description="Email test trên domain riêng")
    sub = p.add_subparsers(dest="cmd", required=True)
    new = sub.add_parser("new", help="tạo địa chỉ ngẫu nhiên")
    new.add_argument("-n", "--count", type=int, default=1, choices=range(1, 101), metavar="1-100")
    new.add_argument("-l", "--label", default="")
    new.add_argument("-d", "--domain", help="domain cụ thể (mặc định: chọn ngẫu nhiên domain còn hoạt động)")
    dom = sub.add_parser("domains", help="liệt kê domain và tình trạng")
    dom.add_argument("--check", action="store_true", help="kiểm tra lại MX trước khi liệt kê")
    dom.add_argument("--mailtm", action="store_true", help="thêm các domain miễn phí của mail.tm")
    dom.add_argument("--remove", metavar="DOMAIN", help="gỡ một domain (địa chỉ và thư cũ được giữ)")
    sub.add_parser("list", help="liệt kê địa chỉ")
    for name, text in (("inbox", "xem thư"), ("otp", "in mã OTP của thư mới nhất")):
        c = sub.add_parser(name, help=text)
        c.add_argument("address")
        if name == "otp":
            c.add_argument("-w", "--wait", type=float, default=30)
    sub.add_parser("export", help="xuất CSV").add_argument("file")
    sub.add_parser("cleanup", help="xoá dữ liệu cũ").add_argument("--days", type=int, default=7)
    sub.add_parser("import-sqlite", help="chép toàn bộ dữ liệu từ file SQLite vào database đang dùng"
                   " (DATABASE_URL, vd. Supabase)").add_argument("file", help="vd. mailgen.db")
    usr = sub.add_parser("user", help="tạo người dùng hoặc đặt lại mật khẩu (mật khẩu: biến MAILGEN_PASSWORD hoặc hỏi)")
    usr.add_argument("username")
    usr.add_argument("--role", choices=("admin", "user"), default="user")
    usr.add_argument("--name", default="")
    args = p.parse_args(argv)
    if service:
        return _run(p, args, service)
    svc = MailService(Settings.from_env())
    try:
        return _run(p, args, svc)
    finally:
        svc.db.close()   # Postgres: stop the pool's threads so the command exits at once


def _run(p: argparse.ArgumentParser, args, svc: MailService) -> int:
    if args.cmd == "new":
        try:
            created = svc.create(args.count, args.label, domain=args.domain and args.domain.lower())
        except NoDomainAvailable:
            print("Không tạo được: domain này đang tắt/hỏng, hoặc không còn domain nào dùng được "
                  "(xem: python -m mailgen.cli domains --check)", file=sys.stderr)
            return 1
        for a in created:
            print(f"{a['address']}\t{a['name']}")
    elif args.cmd == "domains":
        if args.remove and not svc.db.delete_domain(args.remove.strip().lower()):
            print(f"Không có domain {args.remove}", file=sys.stderr)
            return 1
        if args.mailtm:
            try:
                svc.enable_mailtm()
            except MailTmError as exc:
                print(f"mail.tm không phản hồi: {exc}", file=sys.stderr)
                return 1
        for d in (svc.check_domains() if args.check else svc.db.list_domains()):
            state = d["status"] if d["active"] else "off"
            source = "mail.tm" if d["provider"] == "mailtm" else "riêng"
            print(f"{d['name']}\t{source}\t{state}\t{d['address_count']} địa chỉ\t{d['detail']}")
    elif args.cmd == "list":
        for a in svc.db.list_addresses():
            print(f"{a['address']}\t{a['name']}\t{a['label']}")
    elif args.cmd == "inbox":
        print(json.dumps(svc.messages(args.address.lower()), ensure_ascii=False, indent=2))
    elif args.cmd == "otp":
        message = svc.latest(args.address.lower(), args.wait)
        if not message or not message["codes"]:
            print("Không tìm thấy mã", file=sys.stderr)
            return 1
        print(message["codes"][0])
    elif args.cmd == "export":
        Path(args.file).write_text(svc.export_csv(), encoding="utf-8-sig", newline="")
    elif args.cmd == "user":
        return _upsert_user(svc, args)
    elif args.cmd == "import-sqlite":
        return _import_sqlite(svc, args.file)
    elif args.cmd == "cleanup":
        if args.days < 0:
            p.error("--days phải >= 0")
        print(f"Đã xoá {svc.db.cleanup(args.days)} địa chỉ")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # tên tiếng Việt trên console Windows
    sys.exit(main())

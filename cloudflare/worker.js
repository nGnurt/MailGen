// Email Worker: chuyển thư nhận được về app MailGen.
// Biến cần đặt: INGEST_URL (https://<app-cua-ban>/ingest), INGEST_TOKEN (secret).
// Dùng chung cho nhiều domain: đặt Catch-all của mỗi domain trỏ về cùng Worker này.
export default {
  async email(message, env) {
    if (message.rawSize > 2_000_000) return message.setReject("Message too large");
    const res = await fetch(env.INGEST_URL, {
      method: "POST",
      headers: {
        "content-type": "message/rfc822",
        "x-ingest-token": env.INGEST_TOKEN,
        "x-rcpt-to": message.to,
        "x-mail-from": message.from,
      },
      body: await new Response(message.raw).arrayBuffer(),
    });
    if (!res.ok) throw new Error(`Ingest failed: ${res.status}`);
  },
};

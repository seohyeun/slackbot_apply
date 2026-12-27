// 슬랙 멘션을 받아 Claude 예약 작업을 깨우는 중계 코드 (Cloudflare Workers).
// 답은 만들지 않는다. "찾아보고 있어요"를 먼저 올리고, 예약 작업이 그 메시지를 답으로 바꾼다.

const WAITING = "찾아보고 있어요. 몇 분 걸릴 수 있어요.";
const HELP = "무엇이 궁금하세요? 예: 이번 주에 마감되는 공고 알려줘";
const LIMIT = "Claude 사용 한도에 걸려 지금은 답할 수 없어요. 한도가 풀린 뒤 다시 물어봐 주세요.";
const FAILED = "문제가 생겨 답하지 못했어요. 중계 서버 기록을 확인해 주세요.";

export default {
  async fetch(request, env, ctx) {
    if (request.method !== "POST") return new Response("ok");
    const body = await request.text();
    if (!(await isFromSlack(request.headers, body, env.SLACK_SIGNING_SECRET))) {
      return new Response("invalid signature", { status: 401 });
    }
    const payload = JSON.parse(body);
    if (payload.type === "url_verification") return new Response(payload.challenge);

    const event = payload.event ?? {};
    // 슬랙이 같은 질문을 다시 보낸 것이면 무시한다. 사용량이 드는 기능이라 정해 둔 사용자에게만 답한다.
    const isRetry = request.headers.has("x-slack-retry-num");
    if (event.type === "app_mention" && event.user === env.SLACK_USER_ID && !isRetry) {
      // 슬랙은 3초 안에 응답을 받아야 해서, 나머지 일은 응답한 뒤에 한다.
      ctx.waitUntil(handleMention(event, env));
    }
    return new Response("ok");
  },
};

async function handleMention(event, env) {
  const thread_ts = event.thread_ts ?? event.ts;
  const question = event.text.replace(/<@[^>]+>/g, "").trim();
  if (!question) {
    await slack(env, "chat.postMessage", { channel: event.channel, thread_ts, text: HELP });
    return;
  }
  const waiting = await slack(env, "chat.postMessage", { channel: event.channel, thread_ts, text: WAITING });
  let problem = FAILED;
  try {
    const response = await fetch(env.TASK_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.TASK_TOKEN}`,
        "anthropic-version": "2026-10-21",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        text: JSON.stringify({
          question,
          channel: event.channel,
          answer_ts: waiting.ts,
          question_ts: event.ts,
          thread_ts: event.thread_ts ?? null,
        }),
      }),
    });
    if (response.ok) return;
    console.error("예약 작업 호출 실패", response.status, await response.text());
    if (response.status === 429) problem = LIMIT;
  } catch (error) {
    console.error("예약 작업 호출 실패", error);
  }
  await slack(env, "chat.update", { channel: event.channel, ts: waiting.ts, text: problem });
}

async function slack(env, method, body) {
  const response = await fetch(`https://slack.com/api/${method}`, {
    method: "POST",
    headers: { Authorization: `Bearer ${env.SLACK_BOT_TOKEN}`, "Content-Type": "application/json; charset=utf-8" },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!result.ok) throw new Error(`슬랙 ${method} 실패: ${result.error}`);
  return result;
}

// https://docs.slack.dev/authentication/verifying-requests-from-slack
async function isFromSlack(headers, body, secret) {
  const timestamp = headers.get("x-slack-request-timestamp") ?? "";
  const signature = headers.get("x-slack-signature") ?? "";
  if (!(Math.abs(Date.now() / 1000 - Number(timestamp)) < 300)) return false;
  if (!/^v0=[0-9a-f]{64}$/.test(signature)) return false;
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    "raw", encoder.encode(secret), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
  const bytes = Uint8Array.from(signature.slice(3).match(/../g), (hex) => parseInt(hex, 16));
  return crypto.subtle.verify("HMAC", key, bytes, encoder.encode(`v0:${timestamp}:${body}`));
}

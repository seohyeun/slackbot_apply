import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { afterEach, test } from "node:test";
import worker from "../relay/worker.mjs";

const env = {
  SLACK_SIGNING_SECRET: "secret", SLACK_BOT_TOKEN: "bot", SLACK_USER_ID: "U",
  TASK_URL: "https://task.example/fire", TASK_TOKEN: "task",
};
const mention = { type: "app_mention", user: "U", channel: "C", ts: "2.0", text: "<@B> 마감 임박 공고?" };
const realFetch = globalThis.fetch;
afterEach(() => { globalThis.fetch = realFetch; });

async function send(payload, { secret = "secret", age = 0, headers = {}, taskStatus = 200 } = {}) {
  const calls = [];
  globalThis.fetch = async (url, init) => {
    calls.push({ url, body: JSON.parse(init.body) });
    return url === env.TASK_URL ? new Response("{}", { status: taskStatus }) : Response.json({ ok: true, ts: "9.0" });
  };
  const body = JSON.stringify(payload);
  const timestamp = String(Math.floor(Date.now() / 1000) - age);
  const signature = "v0=" + createHmac("sha256", secret).update(`v0:${timestamp}:${body}`).digest("hex");
  const jobs = [];
  const response = await worker.fetch(new Request("https://relay.example", {
    method: "POST", body,
    headers: { "x-slack-request-timestamp": timestamp, "x-slack-signature": signature, ...headers },
  }), env, { waitUntil: (job) => jobs.push(job) });
  await Promise.all(jobs);
  return { response, calls };
}

test("슬랙 주소 확인에 답한다", async () => {
  const { response } = await send({ type: "url_verification", challenge: "abc" });
  assert.equal(await response.text(), "abc");
});

test("서명이 틀리거나 오래된 요청은 거절한다", async () => {
  for (const options of [{ secret: "wrong" }, { age: 600 }, { headers: { "x-slack-signature": "v0=zz" } }]) {
    const { response, calls } = await send({ event: mention }, options);
    assert.equal(response.status, 401);
    assert.equal(calls.length, 0);
  }
});

test("질문을 예약 작업에 넘긴다", async () => {
  const { response, calls } = await send({ event: { ...mention, thread_ts: "1.0" } });
  assert.equal(response.status, 200);
  assert.deepEqual(calls.map((c) => c.url), ["https://slack.com/api/chat.postMessage", env.TASK_URL]);
  assert.equal(calls[0].body.thread_ts, "1.0");
  assert.deepEqual(JSON.parse(calls[1].body.text), {
    question: "마감 임박 공고?", channel: "C", answer_ts: "9.0", question_ts: "2.0", thread_ts: "1.0",
  });
});

test("다른 사람, 다시 보낸 요청, 다른 이벤트는 무시한다", async () => {
  assert.equal((await send({ event: { ...mention, user: "X" } })).calls.length, 0);
  assert.equal((await send({ event: mention }, { headers: { "x-slack-retry-num": "1" } })).calls.length, 0);
  assert.equal((await send({ event: { ...mention, type: "message" } })).calls.length, 0);
});

test("질문이 비어 있으면 예약 작업을 부르지 않는다", async () => {
  const { calls } = await send({ event: { ...mention, text: "<@B>" } });
  assert.deepEqual(calls.map((c) => c.url), ["https://slack.com/api/chat.postMessage"]);
});

test("한도에 걸리면 슬랙에 알린다", async () => {
  const { calls } = await send({ event: mention }, { taskStatus: 429 });
  assert.match(calls.at(-1).body.text, /한도/);
  assert.equal(calls.at(-1).body.ts, "9.0");
});

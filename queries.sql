-- python3 run_queries.py 로 실행. 표 4개를 공고 번호(posting_id)로 연결한다.
-- postings: 보낸 공고 / reactions: 👀 interest, ⭐ star, 👍 like, 👎 dislike
-- labels: 직무·산업 분류 / days: 그날 공고를 확인했는지
--
-- 반응 규칙이 2026-12-28 발송분부터 바뀌었다.
--   전: 👍 👎 ⭐를 달고, 무반응은 '모름'                       → [2] ~ [4]
--   후: 관심 있는 공고에만 👀(또는 ⭐), 다 본 날은 첫 메시지에 ✅      → [5], [6]
--       ✅가 있는 날의 무반응은 '관심 없음', 없는 날은 계산에서 뺀다

-- [1] 날짜별 발송 수와 반응 수: 데이터가 꾸준히 쌓이고 있나?
SELECT date(p.first_sent_at, '+9 hours') AS sent_date,
       COUNT(*)            AS sent,
       SUM(p.is_card)      AS cards,      -- 반응을 구분할 수 있게 한 건씩 보낸 공고
       COUNT(r.posting_id) AS reacted
FROM postings p
LEFT JOIN (SELECT DISTINCT posting_id FROM reactions WHERE removed_at = '') r USING (posting_id)
GROUP BY sent_date
ORDER BY sent_date;

-- [2] (이전 규칙) 적합도 점수별 반응: 점수가 높을수록 정말 더 좋아했나?
SELECT p.fit_score,
       COUNT(*)                                                 AS cards,
       COUNT(r.posting_id)                                      AS reacted,
       SUM(r.positive)                                          AS positive,
       SUM(1 - r.positive)                                      AS negative
FROM postings p
LEFT JOIN (SELECT posting_id, MAX(reaction IN ('like', 'star')) AS positive
           FROM reactions WHERE removed_at = '' GROUP BY posting_id) r USING (posting_id)
WHERE p.is_card = 1 AND p.fit_score <> '' AND date(p.first_sent_at, '+9 hours') < '2026-12-28'
GROUP BY p.fit_score
ORDER BY p.fit_score DESC;

-- [3] (이전 규칙) 직무별 반응: 어떤 직무에서 추천이 빗나가나?
SELECT l.job_category,
       COUNT(*)            AS cards,
       COUNT(r.posting_id) AS reacted,
       SUM(r.positive)     AS positive,
       SUM(1 - r.positive) AS negative
FROM postings p
JOIN labels l USING (posting_id)
LEFT JOIN (SELECT posting_id, MAX(reaction IN ('like', 'star')) AS positive
           FROM reactions WHERE removed_at = '' GROUP BY posting_id) r USING (posting_id)
WHERE p.is_card = 1 AND date(p.first_sent_at, '+9 hours') < '2026-12-28'
GROUP BY l.job_category
ORDER BY reacted DESC, cards DESC;

-- [4] (이전 규칙) 점수는 높았는데(4점 이상) 👎를 받은 공고: 어떤 직무·산업인가?
SELECT p.posting_id, p.fit_score, l.job_category, l.industry
FROM postings p
JOIN reactions r USING (posting_id)
JOIN labels l USING (posting_id)
WHERE r.reaction = 'dislike' AND r.removed_at = '' AND p.fit_score >= '4'
  AND date(p.first_sent_at, '+9 hours') < '2026-12-28'
ORDER BY p.fit_score DESC, p.posting_id;

-- [5] (새 규칙) 적합도 점수별 관심 비율(%): 점수가 높을수록 관심 비율도 높은가?
SELECT p.fit_score,
       COUNT(*)                                          AS shown,
       COUNT(r.posting_id)                               AS interested,
       ROUND(100.0 * COUNT(r.posting_id) / COUNT(*), 1)  AS interest_rate
FROM postings p
JOIN days d ON d.sent_date = date(p.first_sent_at, '+9 hours') AND d.checked = '1'
LEFT JOIN (SELECT DISTINCT posting_id FROM reactions
           WHERE reaction IN ('interest', 'star', 'like') AND removed_at = '') r USING (posting_id)
WHERE d.sent_date >= '2026-12-28' AND p.is_card = 1
GROUP BY p.fit_score
ORDER BY p.fit_score DESC;

-- [6] (새 규칙) 직무별 관심 비율(%): 어떤 직무를 더 추천해야 하나?
SELECT l.job_category,
       COUNT(*)                                          AS shown,
       COUNT(r.posting_id)                               AS interested,
       ROUND(100.0 * COUNT(r.posting_id) / COUNT(*), 1)  AS interest_rate
FROM postings p
JOIN days d ON d.sent_date = date(p.first_sent_at, '+9 hours') AND d.checked = '1'
JOIN labels l USING (posting_id)
LEFT JOIN (SELECT DISTINCT posting_id FROM reactions
           WHERE reaction IN ('interest', 'star', 'like') AND removed_at = '') r USING (posting_id)
WHERE d.sent_date >= '2026-12-28' AND p.is_card = 1
GROUP BY l.job_category
ORDER BY interest_rate DESC, shown DESC;

-- [7] 운영: 봇이 약속대로 보내고 있나?
SELECT COUNT(*) AS 점검한_날,
       SUM(status = 'ok') AS 정상,
       SUM(status = 'warn') AS 경고,
       SUM(status = 'fail') AS 발송_실패,
       ROUND(AVG(CASE WHEN cards > 0 THEN cards END), 1) AS 하루_평균_공고,
       SUM(repeated) AS 중복_공고
FROM runs;

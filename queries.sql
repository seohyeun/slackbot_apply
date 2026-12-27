-- python3 run_queries.py 로 실행. 표 3개를 공고 번호(posting_id)로 연결한다.
-- postings: 보낸 공고 / reactions: 👍 like, 👎 dislike, ⭐ star / labels: 직무·산업 분류

-- [1] 날짜별 발송 수와 반응 수: 데이터가 꾸준히 쌓이고 있나?
SELECT date(p.first_sent_at, '+9 hours') AS sent_date,
       COUNT(*)            AS sent,
       SUM(p.is_card)      AS cards,      -- 반응을 구분할 수 있게 한 건씩 보낸 공고
       COUNT(r.posting_id) AS reacted
FROM postings p
LEFT JOIN (SELECT DISTINCT posting_id FROM reactions WHERE removed_at = '') r USING (posting_id)
GROUP BY sent_date
ORDER BY sent_date;

-- [2] 적합도 점수별 반응: 점수가 높을수록 정말 더 좋아했나?
SELECT p.fit_score,
       COUNT(*)                                                 AS cards,
       COUNT(r.posting_id)                                      AS reacted,
       SUM(r.positive)                                          AS positive,
       SUM(1 - r.positive)                                      AS negative
FROM postings p
LEFT JOIN (SELECT posting_id, MAX(reaction IN ('like', 'star')) AS positive
           FROM reactions WHERE removed_at = '' GROUP BY posting_id) r USING (posting_id)
WHERE p.is_card = 1 AND p.fit_score <> ''
GROUP BY p.fit_score
ORDER BY p.fit_score DESC;

-- [3] 직무별 반응: 어떤 직무에서 추천이 빗나가나?
SELECT l.job_category,
       COUNT(*)            AS cards,
       COUNT(r.posting_id) AS reacted,
       SUM(r.positive)     AS positive,
       SUM(1 - r.positive) AS negative
FROM postings p
JOIN labels l USING (posting_id)
LEFT JOIN (SELECT posting_id, MAX(reaction IN ('like', 'star')) AS positive
           FROM reactions WHERE removed_at = '' GROUP BY posting_id) r USING (posting_id)
WHERE p.is_card = 1
GROUP BY l.job_category
ORDER BY reacted DESC, cards DESC;

-- [4] 점수는 높았는데(4점 이상) 👎를 받은 공고: 어떤 직무·산업인가?
SELECT p.posting_id, p.fit_score, l.job_category, l.industry
FROM postings p
JOIN reactions r USING (posting_id)
JOIN labels l USING (posting_id)
WHERE r.reaction = 'dislike' AND r.removed_at = '' AND p.fit_score >= '4'
ORDER BY p.fit_score DESC, p.posting_id;

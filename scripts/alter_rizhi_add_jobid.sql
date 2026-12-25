-- t_rizhi 任务日志：「按任务（c_jobId）查日志」的建表 / 回填脚本。
--
-- 背景：
--   t_rizhi 原来只有 c_shujuid 一个关联字段。convert 和 merge 都会写日志，
--   merge 的 mdDatalistId 取的是 sources[0]（dispatcher.py 的既有设计），
--   所以同一个 c_shujuid 下会同时存在 convert 和 merge 两条日志。
--   查询接口 ORDER BY CreatedOn DESC LIMIT 1 只能拿到最新一条，
--   于是导出页点「日志」时常看到 merge 的日志、看不到 convert 的。
--
--   加上 c_jobId 后按任务精确命中；c_shujuid 保留，
--   供老接口（/other/getlog、/other/joblogs 不带 jobId 时）继续使用。
--
-- jobId 格式：0001018- + 32 位小写 hex（uuid4().hex），共 40 字符。
--
-- 执行方式：在开发库（lowcode_copy）手动执行本脚本。代码不自动建表/改表。

-- ---------------------------------------------------------------------------
-- 1. 先看当前结构
-- ---------------------------------------------------------------------------
SHOW COLUMNS FROM t_rizhi;

-- ---------------------------------------------------------------------------
-- 2. 加列（如果已经有，跳过）
--    允许 NULL：老流程（质检 mcap_quality、旧转换 mcap_converter）没有 jobId，
--    写入 NULL 即可，不影响老查询。
-- ---------------------------------------------------------------------------
-- 先确认是否已存在（0 = 没有，需要执行 ALTER）：
SELECT COUNT(*) AS has_jobid FROM information_schema.COLUMNS
 WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 't_rizhi' AND COLUMN_NAME = 'c_jobId';

ALTER TABLE t_rizhi
    ADD COLUMN c_jobId VARCHAR(80) NULL DEFAULT NULL
    COMMENT '任务 id（t_shujujob.jobId）；老流程为空'
    AFTER c_shujuid;

-- ---------------------------------------------------------------------------
-- 3. 索引（按任务查日志用）。已存在会报 Duplicate key name，可跳过。
-- ---------------------------------------------------------------------------
ALTER TABLE t_rizhi
    ADD KEY idx_jobId (c_jobId);

-- 沿用原有按数据查日志（可能已存在，报错可跳过）
ALTER TABLE t_rizhi
    ADD KEY idx_shujuid (c_shujuid);

-- ---------------------------------------------------------------------------
-- 4. 回填历史日志的 c_jobId（可选，只补空值，不覆盖新写入的）
--
--    注意：c_rizhineirong 存的是 JSON 数组文本，中文被转义成 \uXXXX，
--    所以「开始任务 merge：」在库里的实际样子是
--        \u5f00\u59cb\u4efb\u52a1 merge\uff1a0001018-xxx
--    直接用中文 LIKE 匹配会 0 命中。这里用 ASCII 的 convert / merge 定位，
--    再提取其中的 0001018- + 32 位 hex。
--
--    REGEXP_SUBSTR 在部分 MySQL 版本对量词表现不一致，
--    推荐先用 Python 脚本回填（见 scripts/backfill_rizhi_jobid.py，已提供），
--    或在 MySQL 里执行下面的 UPDATE 后核对长度（应为 40）。
-- ---------------------------------------------------------------------------

-- 4.1 预览
SELECT rizhiId, CreatedOn,
       REGEXP_SUBSTR(c_rizhineirong, '0001018-[0-9a-f]{32}') AS extracted_jobId,
       CHAR_LENGTH(REGEXP_SUBSTR(c_rizhineirong, '0001018-[0-9a-f]{32}')) AS len
  FROM t_rizhi
 WHERE c_jobId IS NULL
   AND c_rizhineirong LIKE '%0001018-%'
 ORDER BY CreatedOn DESC
 LIMIT 50;

-- 4.2 回填
UPDATE t_rizhi
   SET c_jobId = REGEXP_SUBSTR(c_rizhineirong, '0001018-[0-9a-f]{32}')
 WHERE c_jobId IS NULL
   AND REGEXP_SUBSTR(c_rizhineirong, '0001018-[0-9a-f]{32}') IS NOT NULL;

-- 4.3 自查：长度不对的（不为 40）说明正则没取全，需要手工修
SELECT rizhiId, c_jobId, CHAR_LENGTH(c_jobId) AS len
  FROM t_rizhi
 WHERE c_jobId IS NOT NULL AND CHAR_LENGTH(c_jobId) <> 40;

-- ---------------------------------------------------------------------------
-- 5. 校验：加列后结构
-- ---------------------------------------------------------------------------
SHOW COLUMNS FROM t_rizhi;
SHOW INDEX FROM t_rizhi WHERE Key_name IN ('idx_jobId', 'idx_shujuid');

-- ---------------------------------------------------------------------------
-- 回滚（需要时手动执行）
-- ---------------------------------------------------------------------------
-- ALTER TABLE t_rizhi DROP INDEX idx_jobId;
-- ALTER TABLE t_rizhi DROP COLUMN c_jobId;

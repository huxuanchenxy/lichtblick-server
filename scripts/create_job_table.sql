-- 统一任务表：上传入库时由 Dispatcher 写入，调度器据此认领执行
-- 执行：mysql -h<host> -P<port> -uroot -p lowcode_copy < scripts/create_job_table.sql
-- 说明：init_db 的 db.create_all() 也能建出本表，但不会建下面的唯一键/索引，
--       生产环境请用本脚本建表，或在 create_all 之后补执行末尾的 ALTER 语句。
--
-- 去重：只靠 uk_jobId。jobId 由内容维度算 md5 得到（JobRepo.make_job_id），
--       同样的维度永远同一个 id，重复分派自然幂等。
--       维度：normalize/info/quality = (datalistId, jobType)
--             convert = (datalistId, "convert", lerobot|hdf5)
--             merge   = (排序后第一个 datalistId, "merge", 排序后全部 datalistId 拼接)
--       标注更新后要重跑时，在维度里加版本号即可，旧任务自然保留成不同行。
--
-- 一条 merge 对应多个输入数据集，而本表一行只挂一个 mdDatalistId，约定：
--       mdDatalistId       取第一个源数据集（按数据查任务能看到这条合并）
--       jobParams.sources  [{"datalistId","bucket","objectKey"}]，完整输入列表
--       jobParams.bucket   产物上传的桶（取第一个源的桶）

CREATE TABLE IF NOT EXISTS `t_shujujob` (
  `autoId`       BIGINT      NOT NULL AUTO_INCREMENT,
  `jobId`        VARCHAR(64) NOT NULL COMMENT '0001018-<md5(去重维度)>',
  `mdDatalistId` VARCHAR(64) NOT NULL COMMENT '关联 t_datalist.datalistId',
  `jobType`      VARCHAR(32) NOT NULL COMMENT 'normalize / info / quality / convert / merge',
  `jobParams`    JSON        NULL     COMMENT '{"bucket","objectKey","taskType","jobKind",...}',
  `dependsOn`    VARCHAR(64) NULL     COMMENT '前置 jobId，NULL 表示可立即认领',
  `status`       SMALLINT    NOT NULL DEFAULT 1 COMMENT '1待处理 2处理中 3成功 4失败 5取消',
  `retryCount`   INT         NOT NULL DEFAULT 0,
  `maxRetry`     INT         NOT NULL DEFAULT 3,
  `leaseUntil`   DATETIME    NULL     COMMENT '处理中租约到期时间',
  `errorMessage` TEXT        NULL,
  `createdOn`    DATETIME    NULL,
  `createdBy`    VARCHAR(40) NULL,
  `modifiedOn`   DATETIME    NULL,
  `modifiedBy`   VARCHAR(40) NULL,
  `isDeleted`    SMALLINT    NOT NULL DEFAULT 0,
  PRIMARY KEY (`autoId`),
  UNIQUE KEY `uk_jobId` (`jobId`),
  KEY `idx_claim` (`status`, `jobType`, `isDeleted`, `createdOn`),
  KEY `idx_depends` (`dependsOn`, `status`),
  KEY `idx_lease` (`status`, `leaseUntil`),
  KEY `idx_datalist` (`mdDatalistId`, `jobType`, `isDeleted`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='统一数据处理任务表';

-- ---------------------------------------------------------------------------
-- 已建过表的环境（含老 uk_dedupe 的）执行下面两句：
-- ALTER TABLE `t_shujujob` DROP INDEX `uk_dedupe`;
-- ALTER TABLE `t_shujujob`
--   ADD KEY `idx_datalist` (`mdDatalistId`, `jobType`, `isDeleted`);
-- ---------------------------------------------------------------------------

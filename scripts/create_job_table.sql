-- 统一任务表：上传入库时由 Dispatcher 写入，调度器据此认领执行
-- 执行：mysql -h<host> -P<port> -uroot -p lowcode_copy < scripts/create_job_table.sql
-- 说明：init_db 的 db.create_all() 也能建出本表，但不会建下面的唯一键/索引，
--       生产环境请用本脚本建表，或在 create_all 之后补执行末尾的 ALTER 语句。

CREATE TABLE IF NOT EXISTS `t_shujujob` (
  `autoId`       BIGINT      NOT NULL AUTO_INCREMENT,
  `jobId`        VARCHAR(64) NOT NULL COMMENT '0001018-<uuid4hex>',
  `mdDatalistId` VARCHAR(64) NOT NULL COMMENT '关联 t_datalist.datalistId',
  `jobType`      VARCHAR(32) NOT NULL COMMENT 'normalize / quality / convert / merge',
  `jobParams`    JSON        NULL     COMMENT '{"bucket","objectKey","taskType",...}',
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
  UNIQUE KEY `uk_dedupe` (`mdDatalistId`, `jobType`, `isDeleted`),
  KEY `idx_claim` (`status`, `jobType`, `isDeleted`, `createdOn`),
  KEY `idx_depends` (`dependsOn`, `status`),
  KEY `idx_lease` (`status`, `leaseUntil`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='统一数据处理任务表';

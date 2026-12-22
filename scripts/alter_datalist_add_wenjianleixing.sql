-- 给 t_datalist 增加文件类型列 c_wenjianleixing
-- 执行：mysql -h<host> -P<port> -uroot -p lowcode_copy < scripts/alter_datalist_add_wenjianleixing.sql
--
-- 背景：上传入口有 5 种（MCAP / HDF5 / BAG / LeRobot / 图片），底层是「单文件 / 整文件夹」
--       两种模式，用本列在库里区分这条记录属于哪种入口：
--         1 = MCAP 文件     2 = HDF5 文件    3 = BAG 文件
--         4 = LeRobot 数据集（整个文件夹）    5 = 图片文件
--       类型码不参与查重（查重仍是 部门 + 记录名 + 未删除）。
--
-- 幂等说明：以下语句无论列是否已存在都能重复执行。MySQL 不支持
--       ADD COLUMN IF NOT EXISTS，所以用「查 information_schema + 预处理语句」实现：
--       已存在时执行 DO 0（空操作）。
--
-- 为什么不用 init_db：init_db 只跑 db.create_all()，它不会给已存在的老表加列，
--       所以 t_datalist 的新列必须执行本脚本一次。
--
-- 历史数据保持 NULL：老记录上传时没有类型概念，不回溯猜测，避免误标。

SET @ddl := IF(
  (SELECT COUNT(*) FROM information_schema.COLUMNS
   WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 't_datalist'
     AND COLUMN_NAME = 'c_wenjianleixing') = 0,
  'ALTER TABLE `t_datalist` ADD COLUMN `c_wenjianleixing` SMALLINT NULL COMMENT ''文件类型：1-MCAP 2-HDF5 3-BAG 4-LeRobot 5-图片''',
  'DO 0');

PREPARE stmt FROM @ddl;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 把指定数据的挂载机器人（t_datalist.c_suoshushebei）改成新表机器人 t_jiqirenguanli 的 id
--
-- 数据    ：zw0825.mcap  -> 0001003-a5aead6969004bac9297abf254f8d7e6
-- 机器人  ：测试务删      -> 0001038-cf9fe8e441a54accab64f3108c325609（型号字段 c_jiqirenxinghao=2 宇树Max，
--           30Hz；4 条数据流：io_teleop/joint_cmd -> action，io_teleop/joint_states -> observation.state，
--           /ob_camera_01、/ob_camera_02 两路压缩图；是唯一能对上 zw0825 里 topic 的机器人）
--
-- 用法：在开发库 lowcode_copy 里整段执行。执行前先跑第 1 步看结果，确认后再跑第 2 步。
--       两步分开提交，第 1 步只读。


-- ---------------------------------------------------------------- 1. 校验（只读）

-- 1.1 数据当前状态：应看到 1 行，c_wenjianmingcheng = 'zw0825.mcap'，c_suoshushebei 为 NULL
SELECT datalistId, c_wenjianmingcheng, c_suoshushebei, isDeleted
  FROM t_datalist
 WHERE datalistId = '0001003-a5aead6969004bac9297abf254f8d7e6';

-- 1.2 机器人是否存在：应看到 1 行，isDeleted = 0
SELECT jiqirenguanliId, c_jiqirenmingcheng, c_jiqirenxinghao, c_sampling_freq, isDeleted
  FROM t_jiqirenguanli
 WHERE jiqirenguanliId = '0001038-cf9fe8e441a54accab64f3108c325609';

-- 1.3 机器人配的 4 条数据流（导出就按这个来）
SELECT s.c_mingcheng, s.c_feature, s.c_jiemaleixing, s.c_jiemaleixingzhi, s.isDeleted
  FROM t_jiqirenstream s
 WHERE s.mdJiqirenguanliId = '0001038-cf9fe8e441a54accab64f3108c325609'
 ORDER BY s.autoId;

-- 1.4 备份受影响的那一行（把结果存一份，回滚时用）
SELECT * FROM t_datalist
 WHERE datalistId = '0001003-a5aead6969004bac9297abf254f8d7e6';


-- ---------------------------------------------------------------- 2. 更新

START TRANSACTION;

UPDATE t_datalist
   SET c_suoshushebei = '0001038-cf9fe8e441a54accab64f3108c325609'
 WHERE datalistId = '0001003-a5aead6969004bac9297abf254f8d7e6';

-- 2.1 确认影响 1 行、值是机器人 id。不是 1 行就 ROLLBACK
SELECT datalistId, c_wenjianmingcheng, c_suoshushebei
  FROM t_datalist
 WHERE datalistId = '0001003-a5aead6969004bac9297abf254f8d7e6';

-- 确认无误后提交；有问题改成 ROLLBACK;
COMMIT;


-- ---------------------------------------------------------------- 3. 回滚（需要时单独执行）

-- UPDATE t_datalist
--    SET c_suoshushebei = NULL
--  WHERE datalistId = '0001003-a5aead6969004bac9297abf254f8d7e6';

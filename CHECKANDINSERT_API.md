# `/other/checkandinsert` 查重并插入接口

先按**部门 + 文件名**查重，不重复才插入；重复则直接返回，不插入。

- **地址**：`POST /other/checkandinsert`
- **Content-Type**：`application/json`

## 查重规则

同一部门下，文件名相同（未删除的记录）就算重复，**不看项目**。命中重复返回 `code=-1001`，不会插入新记录。

## 请求参数

body 为 JSON，字段可选，不传的用默认值。前端通常传这几个：

| 字段 | 说明 | 
|---|---|
| `ownerDepartment` | 部门 id | 
| `c_wenjianmingcheng` | 记录名：单文件模式=文件名；文件夹模式=文件夹名 | 
| `c_suoshuxiangmu` | 所属项目 id | 
| `c_wenjianleixing` | 文件类型码：mcap=1、hdf5=2、bag=3、lerobot=4、图片=5；不传写 NULL | 

## 文件类型码 `c_wenjianleixing`

`t_datalist.c_wenjianleixing`（smallint）标记这条记录属于哪种上传入口，取值：

| 值 | 类型 | 上传模式 |
|---|---|---|
| 1 | MCAP 文件 | 单个文件 |
| 2 | HDF5 文件 | 单个文件 |
| 3 | BAG 文件 | 单个文件 |
| 4 | LeRobot 数据集 | 整个文件夹 |
| 5 | 图片 | 单个文件 |

- 插入时必须带上该字段，`/insertdatalist` 与 `/checkandinsert` 都会写入；数字字符串（如 `"4"`）按数字入库，缺省或非法值写 `NULL`。
- 该列已在 `UPDATABLE_FIELDS` 白名单内，`/updatedatalist` 也可再次修正。
- 类型码不参与查重：查重口径仍是部门 + 记录名 + 未删除。

## 文件 / 文件夹两种模式

上传分两种，查重口径相同（部门 + 记录名 + 未删除），**每次上传只建一条记录**：

| 模式 | `c_wenjianmingcheng`（记录名/查重键） | `c_wenjianquanlujing`（更新时传） | 下载签名 |
|---|---|---|---|
| 单个文件 | 文件名，如 `after.pdf` | `桶/部门id/文件名` | 后端生成，可下载 |
| 整个文件夹 | 文件夹名，如 `zw0825` | `桶/部门id/文件夹名/`（目录前缀，结尾 `/`） | 后端打包 `<部门id>/<文件夹名>.zip` 后生成 MinIO 预签名 URL |

- 文件夹模式下，文件夹内所有文件按**相对路径**保留目录结构存入 MinIO（如 `部门id/zw0825/data/chunk-000/xxx.parquet`），但数据库只登记一条记录，用文件夹名查重。
- MinIO 无目录对象，单条预签名 URL 无法下载整个文件夹。`/updatedatalist` 在主字段提交后，后端会把该目录流式打包成与文件夹同级的 `<部门id>/<文件夹名>.zip`（临时文件中转、内存恒定、ZIP_STORED 不二次压缩），再生成该 zip 的 MinIO 单文件预签名 GET URL，按
  `[{"name":"<文件夹名>.zip","url":"http://10.89.33.94:4002/uav/<部门id>/<文件夹名>.zip?X-Amz-..."}]`
  回填 `c_fileLocationMinio`，格式与单文件完全一致，平台可直接识别并弹出下载。`c_wenjianquanlujing` 仍为目录前缀，不影响后端任务解析。
- 同一部门下同名文件夹视为重复（`code=-1001`），与文件模式一致。

## 返回值

```json
{ "code": 0, "data": { "datalistId": "0001003-xxxxxxxx" }, "message": "" }
```

| code | 含义 | data |
|---|---|---|
| `0` | 插入成功 | `{ "datalistId": "<业务主键>" }` |
| `-1001` | 同部门同名已存在，未插入 | `null` |
| `1` | 异常 | `null`，`message` 为错误信息 |

HTTP 状态码都是 `200`，用 `code` 判断结果。

## 完整调用流程

实际是三步：先查重插入拿 `datalistId`，上传成功后 `update`，失败/取消则 `delete`。

1. `POST /other/checkandinsert` → `code=0` 拿到 `datalistId`，记录已预插入
2. 文件上传**成功** → `POST /other/updatedatalist` 回填字段
3. 文件上传**失败/取消** → `POST /other/deletedatalist` 逻辑删除这条记录（不删的话，同名文件下次会被判重复拦住）

两个接口的 body 都是 JSON，都用第 1 步拿到的 `datalistId` 定位记录：


## 调用示例

```javascript
// 公共参数（部门 + 项目 + 文件名 + 文件类型）
const key = {
  ownerDepartment: '0000022-00000000000000000000000000000001',
  c_suoshuxiangmu: '0001006-9fc589d816e44e958e405ca1fdaf62d0',
  c_wenjianmingcheng: 'after.pdf',
  c_wenjianleixing: 1, // mcap=1 / hdf5=2 / bag=3 / lerobot=4 / 图片=5
}

// 1. 查重 + 插入
const res = await fetch('/other/checkandinsert', {
  method: 'POST',
  headers: { 'content-type': 'application/json' },
  body: JSON.stringify(key),
}).then((r) => r.json())

if (res.code === -1001) {
  // 同部门下已存在同名文件，结束
  return
}
if (res.code !== 0) {
  // 异常：res.message
  return
}
const datalistId = res.data.datalistId // 保存，用于定位

// 2. 根据上传结果收尾（都用 datalistId 定位）
if (uploadSucceeded) {
  // 成功 → 更新记录：只传 datalistId + 文件路径，签名由后端生成
  const upd = await fetch('/other/updatedatalist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      datalistId,
      c_wenjianquanlujing: fullPath, // 格式：桶/部门id/文件名
    }),
  }).then((r) => r.json())
  const downloadUrl = upd.data?.downloadUrl // 后端生成的 MinIO 预签名（文件夹模式为打包 zip 的签名）
} else {
  // 失败/取消 → 逻辑删除记录
  await fetch('/other/deletedatalist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ datalistId }),
  })
}
```

### 文件夹模式差异

文件夹模式与上面流程完全一致，只有两处不同：

1. `c_wenjianmingcheng` 传**文件夹名**（如 `zw0825`），不是某个文件名；整批文件共用这一条记录和这个查重键。
2. 更新时 `c_wenjianquanlujing` 传**目录前缀**（`桶/部门id/文件夹名/`，结尾带 `/`），后端会流式打包 `<部门id>/<文件夹名>.zip` 并回填该 zip 的 MinIO 预签名 URL，`downloadUrl` 返回同一地址。

文件在 MinIO 中按相对路径保留完整目录结构；查重只按文件夹名判断，同部门同名文件夹会被拦截。

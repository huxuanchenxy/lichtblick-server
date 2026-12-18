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
| `c_wenjianmingcheng` | 文件名 | 
| `c_suoshuxiangmu` | 所属项目 id | 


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
2. 文件上传**成功** → `POST /updatedatalist` 回填字段
3. 文件上传**失败/取消** → `POST /deletedatalist` 逻辑删除这条记录（不删的话，同名文件下次会被判重复拦住）

**`/updatedatalist`**
- body：`datalistId`（定位记录）+ `c_wenjianquanlujing`（`桶/部门id/文件名`）
- 下载签名由后端按 `c_wenjianquanlujing` 自动生成并写入 `c_fileLocationMinio`
- 返回 `data.affected`（更新条数）、`data.downloadUrl`（下载签名，供前端展示）

**`/deletedatalist`**
- body：`{"datalistId": "..."}`
- 返回 `data.affected`（删除条数），逻辑删除（`isDeleted` 置 1）


## 调用示例

```javascript
// 公共参数（部门 + 项目 + 文件名）
const key = {
  ownerDepartment: '0000022-00000000000000000000000000000001',
  c_suoshuxiangmu: '0001006-9fc589d816e44e958e405ca1fdaf62d0',
  c_wenjianmingcheng: 'after.pdf',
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
  const upd = await fetch('/updatedatalist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      datalistId,
      c_wenjianquanlujing: fullPath, // 格式：桶/部门id/文件名
    }),
  }).then((r) => r.json())
  const downloadUrl = upd.data?.downloadUrl // 后端生成的签名，可直接展示
} else {
  // 失败/取消 → 逻辑删除记录
  await fetch('/deletedatalist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ datalistId }),
  })
}
```

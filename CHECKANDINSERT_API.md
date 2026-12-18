# `/other/checkandinsert` 查重并插入接口

先按**部门 + 文件名**查重，不重复才插入；重复则直接返回，不插入。

- **地址**：`POST /other/checkandinsert`
- **Content-Type**：`application/json`

## 查重规则

同一部门下，文件名相同（未删除的记录）就算重复，**不看项目**。命中重复返回 `code=-1001`，不会插入新记录。

## 请求参数

body 为 JSON，字段可选，不传的用默认值。前端通常传这几个：

| 字段 | 说明 | 不传时的默认值 |
|---|---|---|
| `ownerDepartment` | 部门 id | `0000021-00000000000000000000000000000001` |
| `c_wenjianmingcheng` | 文件名 | `20250717_DualPiper_Pen_02.mcap` |
| `c_suoshuxiangmu` | 所属项目 id（写入记录，不参与查重） | `NULL` |
| `c_fileLocationMinio` | 文件 URL 或数组 | 示例预签名 URL |

其余字段（如 `c_dangqianzhuangtai`、`c_shujushichang`、`c_wenjiandaxiao` 等）都可传，不传走默认值。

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
- body：`ownerDepartment` + `c_suoshuxiangmu` + `c_wenjianmingcheng`（定位记录），其余键为要更新的字段，如 `c_fileLocationMinio`、`c_wenjiandaxiao`、`c_shujushichang`、`c_wenjianquanlujing` 等
- 返回 `data.affected`（更新条数）

**`/deletedatalist`**
- body：`ownerDepartment` + `c_suoshuxiangmu` + `c_wenjianmingcheng`
- 返回 `data.affected`（删除条数），逻辑删除（`isDeleted` 置 1）

> 这两个接口的定位条件是**部门 + 项目 + 文件名**三项，传的值必须和 `checkandinsert` 插入时一致，否则匹配不到记录。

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
const datalistId = res.data.datalistId // 保存备用

// 2. 根据上传结果收尾
if (uploadSucceeded) {
  // 成功 → 更新记录，回填文件路径/大小等
  await fetch('/updatedatalist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({
      ...key,
      c_fileLocationMinio: fileUrl,
      c_wenjianquanlujing: objectKey,
      c_wenjiandaxiao: file.size,
    }),
  })
} else {
  // 失败/取消 → 逻辑删除记录
  await fetch('/deletedatalist', {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(key),
  })
}
```

## 两点提醒

- 返回的是 `datalistId`，不是数据库自增 `autoId`；请保存它（目前 update/delete 用三元组定位，不用它）。
- 这个接口是「查重即插入」，适合确认要入库时用；仅做前置校验（如选中文件时判断能否上传）请用 `/checkfilename`。

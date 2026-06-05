# appmsgpublish API：完整已发布文章列表（2026-05-27 实测）

## 问题背景

`list_ex`（`type=9`）主要索引**群发**文章。部分「单独发布」的文章不会出现在 `list_ex` 结果中。

实测案例：新智元 2026-05-27 文章《4万字《壮丽人性》长文首发！》
- `list_ex` 最新日期停在 5/26
- `appmsgpublish`（`type=101_1`）可查到 5/27 条目

## API

```
GET /cgi-bin/appmsgpublish?sub=list&search_field=null
    &begin=0&count=10&type=101_1
    &token={token}&lang=zh_CN&f=json&ajax=1
```

返回字段 `publish_page` 是 **JSON 字符串**，需二次 `json.loads()`：

```python
data = json.loads(xhr_response)
page = json.loads(data["publish_page"])
for item in page["publish_list"]:
    info = json.loads(item["publish_info"])
    for appmsg in info.get("appmsgex", []):
        print(appmsg["title"], appmsg["link"], appmsg["update_time"])
```

## 与 list_ex 对比

| API | 索引范围 | 典型用途 |
|-----|----------|----------|
| `list_ex` + `type=9` | 群发/素材库 | 快速取最近群发 |
| `appmsgpublish` + `type=101_1` | 全部已发布 | 查最新文章、补漏 |

## 限制

- 仍需在**目标公众号后台**登录态下调用（CDP XHR）
- 不能跨账号查他人公众号（与 list_ex 相同）

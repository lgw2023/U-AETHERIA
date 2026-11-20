# Memory Center

## 目的
让用户查看角色记住了什么、依据是什么，并能纠正或遗忘。

## 列表
按 Memory Type、Subject、时间、来源和状态过滤。列表展示摘要、有效性和更新时间，不在列表暴露高敏原文。

## 详情
展示完整内容、证据引用、来源事件、主体、可见范围、置信说明、版本和派生关系。

## 操作
Correct、Forget、Delete Source。危险操作展示影响范围和确认。Forget/Delete 返回 operation_id，页面显示逐阶段清理进度，完成 receipt 前不显示 fully forgotten。

## API
GET memories、GET memory detail、PATCH correction、POST forget、GET operation status。

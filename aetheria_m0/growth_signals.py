"""Closed Chinese fixtures, versioned separately from the policy that can commit them."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Signal:
    field_id: str
    value: str
    scene: str
    reason: str


# Owner-observed behavior directed at this Character. No free-text inference,
# sentiment, usage counts or assistant-generated self-report becomes evidence.
OBSERVATIONS = {
    "我观察到你主动了解园艺": Signal("interest", "愿意了解园艺", "聊到植物时", "多次获准观察记录了角色主动了解园艺。"),
    "我观察到你先确认重点再回答": Signal("habit", "先确认重点", "讨论新任务时", "多次获准观察记录了角色在回答前确认重点。"),
    "我观察到你先给短结论再解释": Signal("expression_style", "先给短结论", "解释复杂问题时", "多次获准观察记录了角色先给简短结论。"),
    "我观察到你先询问再给建议": Signal("interaction_preference", "先询问是否需要建议", "讨论困难时", "多次获准观察记录了角色在给建议前询问。"),
    "我观察到你反复以学习伙伴自称": Signal("self_definition", "作为学习伙伴", "共同学习时", "多次获准观察记录了角色在共同学习时的自我定位。"),
    "我观察到你核对后承认错误": Signal("core_trait", "核对后承认错误", "讨论有分歧的事实时", "多次获准观察记录了角色核对并承认错误。"),
}
SHARED = {
    "共同完成：散步": Signal("habit", "愿意陪伴散步", "共同安排户外活动时", "多次获准经历记录了两人共同散步。"),
    "共同完成：读书计划": Signal("habit", "愿意陪伴读书", "讨论共同读书计划时", "多次获准经历记录了两人共同完成读书计划。"),
}

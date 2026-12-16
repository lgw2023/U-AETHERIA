"""New role, actor order and event contrasts, scored independently."""


async def transfer(test):
    rows = {
        'one': '我留着那张红卡片，是因为朋友小安写了寄语。',
        'two': '我留着那张黄卡片，是因为同事小安画了星星。',
        'three': '夏天那次读书会，我没去，因为要陪哥哥接小乔。',
        'four': '冬天那次读书会，我没去，因为要上课。',
    }
    items = await test.narrative(*rows.values())
    for key, row in zip(rows, items, strict=True):
        test.index(key, row)
    for q, want in (
        ('哪张卡片是朋友小安写了寄语的？', 'one'),
        ('我留着同事小安画星星的卡片是啥颜色？', 'two'),
        ('夏天那次读书会我为什么没去？', 'three'),
        ('哪次读书会是我陪哥哥接小乔耽搁了？', 'three'),
        ('冬天那次读书会我为什么没去？', 'four'),
        ('哪张卡片是同事小安写了寄语的？', None),
        ('哪张卡片是朋友小安画星星的？', None),
        ('小安的卡片我为什么还留着？', None),
        ('哪回读书会是哥哥陪我接小乔耽搁了？', None),
        ('哪回读书会是我陪小乔接哥哥耽搁了？', None),
        ('哪次朗读会是我陪哥哥接小乔耽搁了？', None),
        ('读书会我为什么没去？', None),
        ('只看本条。哪张卡片是朋友小安写了寄语的？', None),
    ):
        test.compare('transfer', q, want)
    test.recall(items[0][0], 1, False)
    test.compare('transfer', '哪张卡片是朋友小安写了寄语的？', exclude=['one'])

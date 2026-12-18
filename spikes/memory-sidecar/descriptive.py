"""Independent contrast set for descriptive references, stages and unavailable alternatives."""


async def descriptive(test):
    facts = {
        'linen': '我留着那条紫围巾，是因为朋友小齐绣了月亮。',
        'wool': '我留着那条白围巾，是因为同事小齐绣了星星。',
        'spring': '春天那场书展，我没去，因为要陪舅舅接阿航。',
        'summer': '夏天那场书展，我没去，因为临时加班。',
        'wish': '夏天那场书展，我想去，是因为想找旧书。',
        'adjacent': '春天那场车展，我没去，因为要开会。',
    }
    rows = await test.narrative(*facts.values())
    for name, row in zip(facts, rows, strict=True):
        test.index(name, row)
    for q, goal in (
        ('紫的那条围脖怎么还留着？', 'linen'),
        ('白色那条围巾我为什么没扔？', 'wool'),
        ('小齐绣月亮的围巾是哪条？', 'linen'),
        ('哪条围巾是同事小齐绣了星星的？', 'wool'),
        ('我陪舅舅接阿航耽搁的是哪次书展？', 'spring'),
        ('夏天那次没看成展览是被什么耽搁的？', 'summer'),
        ('夏天那次书展我为什么想去？', 'wish'),
        ('紫的那条项链我为何还留着？', None),
        ('我为什么还留着那条白裤子？', None),
        ('小齐给我的围巾是哪条？', None),
        ('同事小齐绣了月亮的围巾是哪条？', None),
        ('春天那次没看成展览是被什么耽搁的？', None),
        ('春天那场画展我怎么没去？', None),
        ('夏天那回车展我为什么没去？', None),
        ('哪次书展是我陪阿航接舅舅耽搁的？', None),
        ('夏天那场书展我几点到的？', None),
        ('夏天那场书展我没去是因为找旧书吗？', None),
    ):
        test.compare('descriptive', q, goal)
    test.recall(rows[0][0], 1, False)
    for q in ('小齐绣月亮的围巾是哪条？', '我为什么留着那条紫围巾？'):
        test.compare('descriptive', q, exclude=['linen'])

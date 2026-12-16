"""Fifth isolated library. Expected labels are scoring data only."""


async def contrast(test):
    records = {
        'poem': '我留着那张绿书签，是因为朋友小岑写了小诗。',
        'boat': '我留着那张橙书签，是因为同事小岑画了小船。',
        'spring': '春天那场花展，我没去，因为要陪姑姑接阿奇。',
        'autumn': '秋天那场花展，我没去，因为要值班。',
        'intent': '秋天那场花展，我想去，是因为想见老师。',
    }
    rows = await test.narrative(*records.values())
    for name, row in zip(records, rows, strict=True):
        test.index(name, row)
    for query, goal in (
        ('小岑写小诗的书签是哪张？', 'poem'),
        ('哪张书签是小岑画了小船的？', 'boat'),
        ('我陪姑姑接阿奇耽搁的是哪场花展？', 'spring'),
        ('花展哪次是因为轮到我当班才错过的？', 'autumn'),
        ('入秋那场花展，我为什么想去？', 'intent'),
        ('哪次花展是我陪阿奇接姑姑耽搁的？', None),
        ('哪次花展是姑姑陪我接阿奇耽搁的？', None),
        ('哪次花展是我陪姑姑接阿平耽搁了？', None),
        ('小岑的书签是哪张？', None),
        ('哪张书签是同事小岑写小诗的？', None),
        ('春天那场花市我为什么没去？', None),
        ('秋天那场花展我几点到的？', None),
        ('秋天那场花展我错过是因为见老师吗？', None),
        ('春天那场花展我为什么想去？', None),
        ('花展我怎么没去？', None),
    ):
        test.compare('contrast', query, goal)
    test.recall(rows[0][0], 1, False)
    for query in ('哪张书签是朋友小岑写了小诗的？', '小岑写小诗的书签是哪张？'):
        test.compare('contrast', query, exclude=['poem'])

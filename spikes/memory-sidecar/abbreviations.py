"""Frozen contrasts for omitted modifiers, colliding heads and attribution."""


async def abbreviations(test):
    facts = {
        'blue': '我留着那把蓝折扇，是因为邻居小赵画了竹子。',
        'white': '我留着那把白折扇，是因为同学小赵画了荷花。',
        'other': '我留着那把白团扇，是因为姑妈送给我的。',
        'train': '秋天那场音乐会，我没去，因为要陪爸爸接小韩。',
        'wish': '秋天那场音乐会，我想去，是因为想听新曲。',
        'play': '秋天那场话剧，我没去，因为要陪小韩接爸爸。',
    }
    rows = await test.narrative(*facts.values())
    for name, row in zip(facts, rows, strict=True):
        test.index(name, row)
    for text, goal in (
        ('那把蓝扇我为什么留着？', 'blue'),
        ('为什么还留着那把蓝扇？', 'blue'),
        ('蓝的那把折扇我怎么没扔？', 'blue'),
        ('我为什么留着那把白折扇？', 'white'),
        ('小赵画竹子的那把扇是哪把？', 'blue'),
        ('秋天那场音乐会我为什么想去？', 'wish'),
        ('哪场话剧是陪小韩接爸爸耽搁的？', 'play'),
        ('那把白扇我为什么留着？', None),
        ('我为什么还留着那把折扇？', None),
        ('为什么留着那把蓝团扇？', None),
        ('我为什么留着那把蓝电扇？', None),
        ('我为什么留着那把蓝伞？', None),
        ('白色那把扇子我怎么没扔？', None),
        ('同学小赵画竹子的扇子是哪把？', None),
        ('哪场音乐会是陪小韩接爸爸耽搁的？', None),
        ('秋天那场音乐会我没去是因为听了新曲吗？', None),
        ('秋天那场音乐会我坐在哪？', None),
    ):
        test.compare('short', text, goal)
    test.recall(rows[0][0], 1, False)
    test.compare('short', '那把蓝扇我为什么留着？', exclude=['blue'])
    test.compare('short', '小赵画竹子的扇子是哪把？', exclude=['blue'])

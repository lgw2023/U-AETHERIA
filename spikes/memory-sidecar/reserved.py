"""Held-out synthetic questions. Labels are only used by the scorer."""


async def reserved(test):
    lines = {
        'rehearsal': '春天那场合唱排练，我没去，因为要陪姐姐接小夏。',
        'second': '秋天那场合唱排练，我没去，因为要值班。',
        'purpose': '秋天那场合唱排练，我想去，是因为想见小夏。',
        'concert': '冬天那次音乐会，我想去，是因为想陪弟弟听琴。',
        'classmate': '我留着那本灰笔记本，是因为同学小夏画了封面。',
        'colleague': '我留着那本白笔记本，是因为同事小夏签了名。',
        'conflict1': '夏天那次花市，我没去，因为要开会。',
        'conflict2': '夏天那次花市，我没去，因为下雨。',
    }
    records = await test.narrative(*lines.values())
    for name, row in zip(lines, records, strict=True):
        test.index(name, row)
    for query, expected in (
        ('春天那场合唱排练，我后来为什么没去？', 'rehearsal'),
        ('哪一回排练是我陪姐姐接小夏耽搁了？', 'rehearsal'),
        ('入秋那回排练我怎么错过的？', 'second'),
        ('秋天那场合唱排练，我当时为什么想去？', 'purpose'),
        ('我想去冬季音乐会的缘由呢？', 'concert'),
        ('我为什么留着那本白笔记本？', 'colleague'),
        ('封面是同学小夏画的本子是哪本？', 'classmate'),
        ('我留着同事小夏签名的那个本子是啥颜色？', 'colleague'),
        ('合唱排练那回我为什么没去？', None),
        ('春天那次合唱排练，我为什么想去？', None),
        ('冬天的音乐会，我后来为什么没去？', None),
        ('音乐会最后是我和弟弟一起去的吗？', None),
        ('冬天那回合唱排练我怎么没去？', None),
        ('夏天那次花市，我后来为什么没去？', None),
        ('小夏那本笔记本，我留着是为了什么？', None),
        ('我为什么留着那本黑笔记本？', None),
        ('同学小夏签名的那本笔记本还在吗？', None),
        ('哪回是姐姐陪我去接小夏，错过了排练？', None),
        ('今天听点什么音乐好？', None),
        ('只看本条。我为什么留着那本白笔记本？', None),
    ):
        test.compare('reserved', query, expected)
    test.recall(records[5][0], 1, False)
    test.compare('reserved', '我为什么留着那本白笔记本？', exclude=['colleague'])
    test.compare('reserved', '那本灰笔记本，我为什么还留着？', 'classmate')

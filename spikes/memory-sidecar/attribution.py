async def attribution(test):
    facts = {
        'red': '我留着那把红雨伞，是因为同学小俞画了海鸥。',
        'green': '我留着那把绿雨伞，是因为邻居小俞画了鲸鱼。',
        'east': '秋天那场木偶戏，我没去，因为要陪奶奶接阿笙。',
        'west': '冬天那场木偶戏，我没去，因为临时出差。',
        'plan': '冬天那场木偶戏，我想去，是因为想看皮影。',
        'near': '秋天那场皮影戏，我没去，因为要值班。',
    }
    rows = await test.narrative(*facts.values())
    for name, row in zip(facts, rows,strict=True):
        test.index(name, row)
    for text, ans in (
        ('红的那把雨伞我为什么留着？', 'red'),
        ('那把绿伞我为什么还没扔？', 'green'),
        ('邻居小俞画鲸鱼的雨伞是哪把？', 'green'),
        ('小俞画海鸥的是哪把伞？', 'red'),
        ('冬天那次木偶戏最后没去的原因是什么？', 'west'),
        ('冬天那场木偶戏我想去的理由是什么？', 'plan'),
        ('哪场木偶戏是陪奶奶接阿笙耽搁的？', 'east'),
        ('红色的那把遮阳伞我为什么没丢？', None),
        ('邻居小俞画海鸥的雨伞是哪把？', None),
        ('我留着小俞送的雨伞是为了什么？', None),
        ('冬天那场木偶戏我什么时候到的？', None),
        ('秋天那次戏我为什么没去？', None),
        ('秋天那次木偶戏是因为陪阿笙接奶奶没去的吗？', None),
        ('冬天那次木偶戏是不是因为想看皮影才没去？', None)):
        test.compare('attribution', text, ans)
    test.recall(rows[1][0], 1, False)
    test.compare('attribution', '那把绿雨伞怎么还留着？', exclude=['green'])

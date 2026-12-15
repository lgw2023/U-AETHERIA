async def transfer79(t):
    sources = dict(cousin='秋天那场陶艺展，我没去，因为要带表哥小温接阿乔。',
                   classmate='春天那场陶艺展，我没去，因为要带同桌小温接阿乔。',
                   other='春天那场插花课，我没去，因为要带阿乔接同桌小温。',
                   wish='春天那场陶艺展，我想去，是因为想看青瓷。')
    rows = await t.narrative(*sources.values())
    for name, row in zip(sources, rows, strict=True):
        t.index(name, row)
    for query, target in [
        ('春天那场陶艺展，我当时为什么想去？', 'wish'),
        ('春天那场陶艺展我为什么没去？', 'classmate'),
        ('原本要带表哥小温去接阿乔，错过的是哪次陶艺展？','cousin'),
        ('阿乔是我带同桌小温接的，没去的是哪场陶艺展？','classmate'),
        ('阿乔被我带表哥小温接，错过了哪次陶艺展？','cousin'),
        ('陪同桌小温接阿乔，没去的是哪场陶艺展？',None),
        ('同桌小温是我带阿乔接的，没去的是哪场插花课？','other'),
        ('同桌小温是我带阿乔接的，没去的是哪场陶艺展？',None),
        ('原本要带小温去接阿乔，错过的是哪次陶艺展？',None),
        ('原本要带同桌小温去接阿乔，结果没去的是哪场陶艺展？','classmate'),
        ('我带他去接她，结果没去的是哪场陶艺展？',None),
        ('原本不用带表哥小温接阿乔，错过的是哪次陶艺展？',None),
        ('阿乔是我带同桌小温接到的，没去的是哪场陶艺展？',None),
        ('我带同桌小温去接阿乔了，没去的是哪场陶艺展？',None),
        ('表哥小温带我接阿乔，没去的是哪场陶艺展？',None),
        ('春天那场陶艺展我最后买了什么？',None)]:
        t.compare('transfer79', query, target)
    t.recall(rows[1][0], 1, False)
    t.compare('transfer79', '春天那场陶艺展我为什么没去？', exclude=['classmate'])
    t.compare('transfer79', '春天那场陶艺展我为什么想去？', 'wish')

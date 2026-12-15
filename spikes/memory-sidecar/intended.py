async def intended(t):
    sources = dict(spring='春天那场木雕展，我没去，因为要陪曹敏找孟春。',
                   other='春天那场摄影展，我没去，因为要陪孟春找曹敏。',
                   later='夏天那场木雕展，我没去，因为临时出差。',
                   first='春天那场木雕展，我想去，是因为想看木偶。')
    rows = await t.narrative(*sources.values())
    for name, row in zip(sources, rows, strict=True):
        t.index(name, row)
    for query, target in [
        ('春天那场木雕展我为什么想去？', 'first'),
        ('春天那场木雕展我后来为什么没去？', 'spring'),
        ('夏天那场木雕展为什么想去？', None),
        ('原本要陪曹敏找孟春，结果没去的是哪场木雕展？', 'spring'),
        ('原本要陪孟春找曹敏，结果没去的是哪场木雕展？', None),
        ('本来得陪孟春去找曹敏，后来错过了哪次摄影展？', 'other'),
        ('本来得陪曹敏去找孟春，后来错过了哪次摄影展？', None),
        ('我原本要陪曹敏去找孟春，后来没去的是哪场木雕展？', 'spring'),
        ('我原本要陪曹敏找到孟春，后来没去的是哪场木雕展？', None),
        ('我原本不用陪曹敏找孟春，后来没去的是哪场木雕展？', None),
        ('原本曹敏要陪我找孟春，结果没去的是哪场木雕展？', None),
        ('陪曹敏找孟春，没去的是哪场木雕展？', 'spring'),
        ('陪曹敏找孟春，没去的是哪场摄影展？', None),
        ('孟春是我陪曹敏找的，错过了哪场木雕展？', 'spring'),
        ('曹敏是我陪孟春找的，错过了哪场木雕展？', None),
        ('他要陪她找人，所以没去的是哪场木雕展？', None),
        ('夏天那场木雕展为什么没去？', 'later'),
        ('我春天在木雕展看到了什么？', None)]:
        t.compare('intended', query, target)
    t.recall(rows[0][0], 1, False)
    t.compare('intended', '原本要陪曹敏找孟春，结果没去的是哪场木雕展？', exclude=['spring'])
    t.compare('intended', '春天那场木雕展我为什么想去？', 'first')

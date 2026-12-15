"""Frozen transfer set. Preserve predicate direction and obligation."""
async def loom80(t):
    rows = await t.narrative('秋天那场织物展，我没去，因为得陪邻居小荷接方老师。',
                             '春天那场织物展，我没去，因为得陪表妹小荷接方老师。',
                             '春天那场木雕展，我没去，因为得陪方老师接表妹小荷。',
                             '秋天那场织物展，我想去，是因为想看蜡染。')
    for key, row in zip(('neighbor', 'cousin', 'teacher', 'plan'), rows, strict=True):
        t.index(key, row)
    for q, target in [
        ('秋天那场织物展为什么想去？', 'plan'),
        ('春天那场织物展为什么没去？', 'cousin'),
        ('方老师是我陪邻居小荷接的，错过的是哪场织物展？', 'neighbor'),
        ('表妹小荷是我陪方老师接的，错过的是哪次木雕展？', 'teacher'),
        ('本来得陪表妹小荷去接方老师，错过的是哪次织物展？', 'cousin'),
        ('我得陪邻居小荷接方老师，没去的是哪场织物展？', 'neighbor'),
        ('方老师被我陪表妹小荷接，没去的是哪次织物展？', 'cousin'),
        ('小荷陪我接方老师，错过的是哪场织物展？', None),
        ('得陪小荷接方老师，错过的是哪场织物展？', None),
        ('方老师是我陪邻居小荷接到的，错过的是哪次织物展？', None),
        ('我没有陪表妹小荷接方老师，错过的是哪次织物展？', None),
        ('我陪方老师接表妹小荷，错过的是哪次织物展？', None),
        ('邻居小荷是我陪方老师接的，错过的是哪次木雕展？', None),
        ('她接我，没去的是哪场展？', None),
        ('我在织物展上看到了哪种蜡染？', None),
        ('夏天那场织物展为什么没去？', None)]:
        t.compare('loom80', q, target)
    t.recall(rows[0][0], 1, False)
    t.compare('loom80', '秋天那场织物展为什么没去？', exclude=['neighbor'])
    t.compare('loom80', '春天那场木雕展为什么没去？', 'teacher')

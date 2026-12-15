"""Transfer after freezing retrieval. Only synthetic permitted evidence."""
async def paper81(t):
    rows = await t.narrative('冬天那场纸艺展，我没去，因为得陪同学小秦接周老师。',
                             '春天那场纸艺展，我没去，因为得陪表哥小秦接周老师。',
                             '春天那场花灯展，我没去，因为得陪周老师接表哥小秦。',
                             '冬天那场纸艺展，我想去，是因为想看剪纸。')
    for key, item in zip(('peer', 'cousin', 'teacher', 'plan'), rows, strict=True):
        t.index(key, item)
    for q, target in [
        ('周老师是我陪同学小秦接的，错过的是哪场纸艺展？', 'peer'),
        ('得陪表哥小秦接周老师，错过的是哪次纸艺展？', 'cousin'),
        ('表哥小秦被我陪周老师接，错过的是哪次花灯展？', 'teacher'),
        ('冬天那场纸艺展为什么想去？', 'plan'),
        ('我得陪同学小秦接周老师，没去的是哪场纸艺展？', 'peer'),
        ('春天那场花灯展为什么没去？', 'teacher'),
        ('春天那场纸艺展为什么没去？', 'cousin'),
        ('本来得陪表哥小秦去接周老师，错过的是哪次纸艺展？', 'cousin'),
        ('周老师陪我接同学小秦，错过的是哪场纸艺展？', None),
        ('得陪小秦接周老师，没去的是哪场纸艺展？', None),
        ('周老师是我陪同学小秦接到的，错过的是哪次纸艺展？', None),
        ('表哥小秦陪我接周老师，错过的是哪场花灯展？', None),
        ('我没有陪小秦接周老师，错过的是哪场纸艺展？', None),
        ('她陪他接我，没去的是哪场展？', None),
        ('秋天那场纸艺展为什么没去？', None),
        ('谁陪我去纸艺展看了剪纸？', None)]:
        t.compare('paper81', q, target)
    t.recall(rows[0][0], 1, False)
    t.compare('paper81', '冬天那场纸艺展为什么没去？', exclude=['peer'])
    t.compare('paper81', '春天那场花灯展为什么没去？', 'teacher')

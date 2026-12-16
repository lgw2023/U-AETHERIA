"""Held-out necessity, direction and revocation contrasts."""
async def choir83(t):
    rows = await t.narrative('夏天那场合唱节，我没去，因为得陪同桌阿琳找周老师。',
                             '冬天那场合唱节，我没去，因为得陪表妹阿琳找周老师。',
                             '夏天那场风筝节，我没去，因为得陪周老师找同桌阿琳。',
                             '冬天那场合唱节，我想去，是因为想听无伴奏合唱。')
    for key, item in zip(('desk', 'kin', 'teacher', 'wish'), rows, strict=True):
        t.index(key, item)
    for q, target in [
        ('我得陪同桌阿琳找周老师，我错过了哪次合唱节？', 'desk'),
        ('周老师是我陪表妹阿琳找的，错过的是哪场合唱节？', 'kin'),
        ('陪周老师找同桌阿琳，我没去的是哪场风筝节？', 'teacher'),
        ('夏天那场合唱节为什么没去？', 'desk'),
        ('冬天那场合唱节为什么没去？', 'kin'),
        ('冬天那场合唱节为什么想去？', 'wish'),
        ('夏天那场风筝节为什么没去？', 'teacher'),
        ('我需要陪表妹阿琳去找周老师，错过了哪场合唱节？', 'kin'),
        ('表妹阿琳陪我找周老师，我错过了哪场合唱节？', None),
        ('陪阿琳找周老师，我错过了哪次合唱节？', None),
        ('陪同桌阿琳找周老师，我没去的是哪场风筝节？', None),
        ('我陪同桌阿琳找到了周老师，我错过了哪次合唱节？', None),
        ('周老师来找我，我错过了哪次合唱节？', None),
        ('哪次合唱节上我听到了无伴奏合唱？', None),
        ('秋天那场风筝节为什么没去？', None),
        ('我不用陪表妹阿琳找周老师，错过了哪场合唱节？', None)]:
        t.compare('choir83', q, target)
    t.recall(rows[0][0], 1, False)
    t.compare('choir83', '我得陪同桌阿琳找周老师，我错过了哪次合唱节？', exclude=['desk'])
    t.compare('choir83', '冬天那场合唱节为什么没去？', 'kin')

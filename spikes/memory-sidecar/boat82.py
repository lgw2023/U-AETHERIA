"""New subject and recipient order, frozen before the first isolated run."""
async def boat82(t):
    rows = await t.narrative('春天那场船模展，我没去，因为得陪室友小唐接吴老师。',
                             '秋天那场船模展，我没去，因为得陪堂弟小唐接吴老师。',
                             '春天那场航海展，我没去，因为得陪吴老师接堂弟小唐。',
                             '秋天那场船模展，我想去，是因为想看木帆船。')
    for key,item in zip(('roommate','cousin','teacher','plan'),rows,strict=True):
        t.index(key,item)
    for q, target in [
        ('陪室友小唐接吴老师，我错过了哪次船模展？','roommate'),
        ('吴老师是我陪堂弟小唐接的，错过的是哪场船模展？','cousin'),
        ('我得陪吴老师接堂弟小唐，没去的是哪场航海展？','teacher'),
        ('春天那场船模展为什么没去？','roommate'),
        ('秋天那场船模展为什么没去？','cousin'),
        ('秋天那场船模展为什么想去？','plan'),
        ('春天那场航海展为什么没去？','teacher'),
        ('我本来得陪室友小唐去接吴老师，错过的是哪场船模展？','roommate'),
        ('室友小唐陪我接吴老师，错过的是哪次船模展？',None),
        ('陪小唐接吴老师，没去的是哪场船模展？',None),
        ('吴老师陪我去接堂弟小唐，错过的是哪次航海展？',None),
        ('我陪堂弟小唐接到了吴老师，错过的是哪次船模展？',None),
        ('吴老师去接我，我错过了哪场船模展？',None),
        ('船模展上我和谁一起看了木帆船？',None),
        ('冬天那场航海展为什么没去？',None),
        ('我没有陪室友小唐接吴老师，错过的是哪次船模展？',None)]:
        t.compare('boat82',q,target)
    t.recall(rows[1][0],1,False)
    t.compare('boat82','秋天那场船模展为什么没去？',exclude=['cousin'])
    t.compare('boat82','秋天那场船模展为什么想去？','plan')

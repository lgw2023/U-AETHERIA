async def handover(t):
    sources = dict(friend='秋天那场茶会，我没去，因为要带同学小秦接阿鹿。',
                   sister='春天那场茶会，我没去，因为要带表妹小秦接阿鹿。',
                   trip='秋天那场游园会，我没去，因为要带阿鹿接同学小秦。',
                   aim='秋天那场茶会，我想去，是因为想学点茶。')
    rows = await t.narrative(*sources.values())
    for name, row in zip(sources, rows, strict=True):
        t.index(name, row)
    for query, target in [
        ('秋天那场茶会当时为什么想去？', 'aim'),
        ('秋天那场茶会后来到底为什么没去？', 'friend'),
        ('春天那场茶会后来为什么没去？', 'sister'),
        ('春天那场茶会为什么想去？', None),
        ('原本要带同学小秦接阿鹿，结果没去的是哪场茶会？', 'friend'),
        ('原本要带表妹小秦去接阿鹿，错过的是哪次茶会？', 'sister'),
        ('阿鹿是我带同学小秦接的，没去的是哪场茶会？', 'friend'),
        ('带小秦去接阿鹿，错过的是哪场茶会？', None),
        ('带阿鹿接同学小秦，没去的是哪场茶会？', None),
        ('原本要带阿鹿接同学小秦，结果没去的是哪场游园会？', 'trip'),
        ('原本要带同学小秦接阿鹿，结果没去的是哪场游园会？', None),
        ('我本来得带同事小秦接阿鹿，后来没去的是哪场茶会？', None),
        ('原本同学小秦要带我接阿鹿，错过的是哪场茶会？', None),
        ('我秋天在茶会上学会了什么？', None)]:
        t.compare('handover', query, target)
    t.recall(rows[0][0], 1, False)
    t.compare('handover', '秋天那场茶会后来为什么没去？', exclude=['friend'])
    t.compare('handover', '秋天那场茶会当时为什么想去？', 'aim')

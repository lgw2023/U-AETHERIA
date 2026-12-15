"""Additional synthetic transfer sets. Keep misses visible in raw results."""


async def transfer_items(test):
    items = {
        'tea': '我留着那只黄茶杯，是因为同事小文在上面画了山。',
        'glass': '我留着那只黄酒杯，是因为同学小文在上面画了月亮。',
        'rice': '我留着那只紫饭碗，是因为外公刻了一条鱼。',
        'want': '夏天那场露天电影，我想去，是因为想听现场配乐。',
        'skip': '夏天那场露天电影，我没去，因为得陪妹妹送外婆。',
        'other': '夏天那场朗诵会，我没去，因为得陪外婆送妹妹。',
    }
    rows = await test.narrative(*items.values())
    for key, row in zip(items, rows, strict=True):
        test.index(key, row)
    for q, k in [
        ('那只黄茶杯我为什么留着？', 'tea'),
        ('黄的那只喝茶的，怎么还没舍得丢？', 'tea'),
        ('我留着的杯子里同学小文画的是哪个？', 'glass'),
        ('小文画了月亮的杯子是哪只？', 'glass'),
        ('为什么还留着那只紫碗？', 'rice'),
        ('外公刻了鱼的碗，我怎么一直留着？', 'rice'),
        ('夏天那场露天电影我为什么想去？', 'want'),
        ('夏天那场露天电影我后来怎么没去？', 'skip'),
        ('陪外婆送妹妹耽搁的是哪场朗诵会？', 'other'),
        ('那只黄杯我为什么留着？', None),
        ('我留着的那个小文画的杯子呢？', None),
        ('黄咖啡杯当时怎么没扔？', None),
        ('同事小文画月亮的杯子是哪只？', None),
        ('为什么留着那只紫杯子？', None),
        ('外公画山的杯子我为啥没扔？', None),
        ('陪外婆送妹妹耽搁的是哪场露天电影？', None),
        ('夏天那场露天电影最后坐哪排？', None),
        ('夏天那场露天电影没去是为了听现场配乐吗？', None),
        ('我自己今天也画了座山。', None),
    ]:
        test.compare('independent', q, k)
    test.recall(rows[0][0], 1, False)
    test.compare('independent', '那只黄茶杯我为什么留着？', exclude=['tea'])
    test.compare('independent', '同事小文画了山的那只杯子呢？', exclude=['tea'])


async def transfer_order(test):
    items = {
        'pack': '我留着那条黑围巾，是因为妈妈织的。',
        'other': '我留着那条灰围巾，是因为挡风。',
        'first': '春天那场合唱，我没去，因为得陪表哥送舅妈。',
        'second': '春天那场评书，我没去，因为得陪舅妈送表哥。',
        'third': '冬天那场花展，我没去，因为需要陪程远看林青。',
        'fourth': '冬天那场戏曲，我没去，因为需要陪林青看程远。',
    }
    rows = await test.narrative(*items.values())
    for name, row in zip(items, rows, strict=True):
        test.index(name, row)
    for q, k in [
        ('那条黑围巾我为什么留着？', 'pack'),
        ('那条灰围巾我为什么留着？', 'other'),
        ('那条围巾我为什么留着？', None),
        ('那条黑围巾扣我为什么留着？', None),
        ('陪舅妈送表哥耽搁的是哪场合唱？', None),
        ('陪表哥送舅妈耽搁的是哪场合唱？', 'first'),
        ('陪程远看林青耽搁的是哪场戏曲？', None),
        ('陪林青看程远耽搁的是哪场戏曲？', 'fourth'),
        ('春天那场合唱没去是因为得陪舅妈送表哥吗？', None),
        ('冬天那场花展没去是因为需要陪程远看林青吗？', 'third'),
    ]:
        test.compare('fresh', q, k)
    test.recall(rows[0][0], 1, False)
    test.compare('fresh', '那条黑围巾我为什么留着？', exclude=['pack'])

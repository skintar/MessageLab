"""Стоп-слова для фильтрации частотного анализа (RU + EN)."""

RUSSIAN_STOPWORDS = frozenset(
    """
    а без более бы был была были было быть в вам вас ведь во вот все всего
    всей всем всеми всему всех всю всё всё где да для до его ее её если есть
    еще ещё же за и из или им их к как ко когда кто ли либо мне может можно
    мы на над нами нас не него нее неё ней ни нибудь никак ним ними них но ну
    о об однако он она они оно от перед по под при про с сам сама сами самим
    самими самих само самого себе себя собой собою со совсем та так такая также
    такие такое такой там твой твоя твоё те тебе тебя тем теми то тобой тобою
    того той только том тому тот тою ту ты у уж уже чего чей чем чему что
    чтобы чрез через эта эти этим этими этих это этого этой этом этому этот
    эту я
    """.split()
)

ENGLISH_STOPWORDS = frozenset(
    """
    a an and are as at be but by for from had has have he her hers him his i
    if in into is it its me my no not of on or our ours she so some such than
    that the their theirs them then there these they this those through to too
    under up us was we were what when where which who whom why will with you
    your yours
    """.split()
)

# Слова-шум: междометия, сокращения, однобуквенные
NOISE_WORDS = frozenset(
    """
    ок ой ах эх ух хм мм мда лол кек ржу ну-ну да-да нет-нет хз имхо пж плиз
    спс thx ok lol omg btw imo tbh
    """.split()
)

DEFAULT_STOPWORDS = RUSSIAN_STOPWORDS | ENGLISH_STOPWORDS | NOISE_WORDS

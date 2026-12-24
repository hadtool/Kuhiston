"""Стартовое наполнение: достопримечательности всех регионов и готовые маршруты.

Повторный запуск безопасен: существующие места и маршруты не перезаписываются,
поэтому правки, сделанные в админке, сохраняются.
Координаты сверены с OpenStreetMap, высоты — с моделью рельефа Open-Meteo.
"""

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from places.models import Place, PlaceCategory, Region
from routes.models import Route, RouteStop

CATEGORIES = [
    ("nature", "Природа", "Nature", "Табиат", 2),
    ("culture", "Культура", "Culture", "Фарҳанг", 3),
    ("religious", "Святыни", "Sacred sites", "Зиёратгоҳҳо", 4),
    ("hot_spring", "Горячие источники", "Hot springs", "Чашмаҳои гарм", 5),
]

EASY, OFFROAD, HIKE = "easy_walk", "need_offroad", "mountain_hike"
SPRING, SUMMER, AUTUMN, WINTER = "spring", "summer", "autumn", "winter"
WARM = [SPRING, SUMMER, AUTUMN]

# категория, регион, широта, долгота, высота, минут на посещение, доступ, сезоны, названия, описания
PLACES = [
    ("nature", "sugd", 39.0760, 68.3690, 2190, 180, EASY, [SUMMER, AUTUMN],
     ("Озеро Искандеркуль", "Iskanderkul Lake", "Кӯли Искандар"),
     ("Бирюзовое озеро в Фанских горах, названное, по легенде, в честь Александра Македонского. От берега около получаса пешком до водопада, который зовут Фанской Ниагарой.",
      "A turquoise lake in the Fann Mountains, named, legend says, after Alexander the Great. About half an hour on foot from the shore is a waterfall nicknamed the Fann Niagara.",
      "Кӯли фирӯзаранг дар кӯҳҳои Фон, ки мувофиқи ривоят ба номи Искандари Мақдунӣ гузошта шудааст. Аз соҳил тақрибан ним соат пиёда то шаршараест, ки онро Ниагараи Фон меноманд.")),
    ("nature", "sugd", 39.1437, 67.8568, 2110, 300, OFFROAD, [SUMMER, AUTUMN],
     ("Семь озёр (Маргузорские озёра)", "Seven Lakes (Marguzor Lakes)", "Ҳафткӯл (кӯлҳои Марғузор)"),
     ("Цепочка из семи озёр в ущелье к югу от Пенджикента. Каждое своего цвета, от фиолетового до изумрудного. Дорога узкая, последние озёра удобнее смотреть пешком.",
      "A chain of seven lakes in a gorge south of Panjakent, each a different colour from violet to emerald. The road is narrow and the last lakes are best reached on foot.",
      "Силсилаи ҳафт кӯл дар дараи ҷануби Панҷакент. Ҳар кадоме ранги худро дорад, аз бунафш то зумуррадӣ. Роҳ танг аст, кӯлҳои охиринро пиёда дидан беҳтар аст.")),
    ("nature", "sugd", 39.25268, 68.17184, 2830, 420, HIKE, [SUMMER, AUTUMN],
     ("Куликалонские озёра", "Kulikalon Lakes", "Кӯлҳои Кӯли Калон"),
     ("Россыпь озёр на высокогорном плато под северными стенами Фанских гор. Популярная точка треккинга, лучше закладывать целый день или ночёвку в палатке.",
      "Lakes scattered over a high plateau beneath the north faces of the Fann Mountains. A classic trekking spot: allow a full day or camp overnight.",
      "Кӯлҳои пароканда дар ҳамвории баландкӯҳ зери деворҳои шимолии кӯҳҳои Фон. Ҷойи маъмули кӯҳнавардӣ, як рӯзи пурра ё шабгузаронӣ дар хайма лозим аст.")),
    ("culture", "sugd", 39.34704, 68.06054, 1425, 60, EASY, WARM,
     ("Мавзолей Рудаки в Панджруде", "Rudaki Mausoleum in Panjrud", "Мақбараи Рӯдакӣ дар Панҷрӯд"),
     ("Мавзолей Абуабдулло Рудаки, основоположника персидско-таджикской поэзии, в его родном горном селении.",
      "The mausoleum of Abu Abdullah Rudaki, founder of Persian-Tajik poetry, in his native mountain village.",
      "Мақбараи Абӯабдуллоҳи Рӯдакӣ, асосгузори назми форсу тоҷик, дар зодгоҳи кӯҳистонии ӯ.")),
    ("historical", "sugd", 39.9162, 69.00732, 1020, 60, EASY, WARM,
     ("Холм Муг-Теппе в Истаравшане", "Mug Teppe Hill in Istaravshan", "Теппаи Муғ дар Истаравшан"),
     ("Древнее городище над Истаравшаном с реконструированными воротами. С вершины виден весь старый город.",
      "An ancient citadel above Istaravshan with reconstructed gates and a view over the whole old town.",
      "Шаҳристони қадима болои Истаравшан бо дарвозаҳои барқароршуда. Аз қулла тамоми шаҳри кӯҳна намоён аст.")),
    ("religious", "sugd", 39.9084, 68.9962, 1010, 45, EASY, [],
     ("Мечеть Кок-Гумбаз", "Kok Gumbaz Mosque", "Масҷиди Кӯкгунбаз"),
     ("Мечеть-медресе XV века в Истаравшане, известная своим голубым куполом.",
      "A 15th-century mosque and madrasa in Istaravshan, known for its blue dome.",
      "Масҷид-мадрасаи асри XV дар Истаравшан, ки бо гунбази кабудаш машҳур аст.")),
    ("culture", "sugd", 40.27934, 69.6332, 344, 75, EASY, [],
     ("Базар Панчшанбе", "Panjshanbe Bazaar", "Бозори Панҷшанбе"),
     ("Главный крытый рынок Худжанда: лепёшки, сухофрукты, специи и ткани под высокими расписными сводами.",
      "Khujand's main covered market: bread, dried fruit, spices and textiles under tall painted vaults.",
      "Бозори асосии сарпӯшидаи Хуҷанд: нон, меваи хушк, адвия ва матоъ зери тоқҳои баланди нақшин.")),
    ("religious", "sugd", 40.27891, 69.63066, 342, 45, EASY, [],
     ("Комплекс Шейха Муслихиддина", "Sheikh Muslihiddin Complex", "Маҷмааи Шайх Муслиҳиддин"),
     ("Мечеть, минарет и мавзолей средневекового шейха напротив базара Панчшанбе.",
      "The mosque, minaret and mausoleum of a medieval sheikh, facing Panjshanbe Bazaar.",
      "Масҷид, манора ва мақбараи шайхи асримиёнагӣ дар рӯ ба рӯи бозори Панҷшанбе.")),
    ("culture", "sugd", 40.26926, 69.69203, 360, 75, EASY, [],
     ("Дворец Арбоб", "Arbob Palace", "Қасри Арбоб"),
     ("Дворец культуры колхозной эпохи под Худжандом с резными и расписными залами. Здесь в 1992 году прошла сессия парламента, изменившая ход гражданской войны.",
      "A Soviet-era collective farm palace near Khujand with carved and painted halls. A 1992 session of parliament held here changed the course of the civil war.",
      "Қасри фарҳанги даврони колхозӣ дар назди Хуҷанд бо толорҳои кандакорию нақшин. Соли 1992 дар ин ҷо иҷлосияи парлумон баргузор шуд, ки рафти ҷанги шаҳрвандиро тағйир дод.")),
    ("culture", "dushanbe", 38.58208, 68.77903, 837, 120, EASY, [],
     ("Национальный музей Таджикистана", "National Museum of Tajikistan", "Осорхонаи миллии Тоҷикистон"),
     ("Крупнейший музей страны: природа, археология, искусство и новейшая история. Удобное начало поездки.",
      "The country's largest museum: nature, archaeology, art and modern history. A good place to start a trip.",
      "Бузургтарин осорхонаи кишвар: табиат, бостоншиносӣ, санъат ва таърихи навин. Барои оғози сафар ҷойи мувофиқ.")),
    ("culture", "dushanbe", 38.56642, 68.79051, 830, 75, EASY, [],
     ("Национальный музей древностей", "National Museum of Antiquities", "Осорхонаи миллии бостонии Тоҷикистон"),
     ("Небольшой музей ради одной вещи точно стоит визита: здесь лежит почти 13-метровый спящий Будда из Аджина-Теппа.",
      "A small museum worth visiting for one piece alone: the nearly 13-metre reclining Buddha from Ajina-Teppa.",
      "Осорхонаи хурд, ки танҳо барои як осор ҳам дидан меарзад: Буддои хуфтаи қариб 13-метра аз Аҷинатеппа.")),
    ("culture", "dushanbe", 38.57553, 68.78167, 832, 60, EASY, [],
     ("Парк Рудаки", "Rudaki Park", "Боғи Рӯдакӣ"),
     ("Главный парк столицы с фонтанами, розами и памятником поэту под мозаичной аркой. Приятнее всего вечером.",
      "The capital's main park with fountains, roses and the poet's statue under a mosaic arch. At its best in the evening.",
      "Боғи асосии пойтахт бо фаввораҳо, садбаргҳо ва ҳайкали шоир зери тоқи кошинкорӣ. Бегоҳӣ махсусан дилнишин аст.")),
    ("culture", "dushanbe", 38.57393, 68.78536, 832, 30, EASY, [],
     ("Монумент Исмоила Сомони", "Ismoil Somoni Monument", "Муҷассамаи Исмоили Сомонӣ"),
     ("Памятник основателю государства Саманидов под золотой аркой на центральной площади.",
      "The monument to the Samanid ruler under a golden arch on the capital's central square.",
      "Муҷассамаи асосгузори давлати Сомониён зери тоқи тиллоӣ дар майдони марказӣ.")),
    ("culture", "dushanbe", 38.58277, 68.76854, 835, 75, EASY, [],
     ("Дворец Кохи Навруз", "Kokhi Navruz Palace", "Кохи Наврӯз"),
     ("Дворец, где собраны работы таджикских мастеров: резьба по дереву и ганчу, мозаика, роспись. Каждый зал в своей технике.",
      "A palace that showcases Tajik craftsmanship: wood and plaster carving, mosaics and painting, with each hall in its own technique.",
      "Кохе, ки ҳунари устоҳои тоҷикро гирд овардааст: кандакорӣ дар чӯбу гаҷ, кошинкорӣ, наққошӣ. Ҳар толор услуби худро дорад.")),
    ("nature", "rrp", 38.8536, 69.00258, 2390, 240, EASY, [WINTER, SUMMER],
     ("Сафед-Дара", "Safed Dara", "Сафеддара"),
     ("Горнолыжный курорт к северу от Душанбе. Зимой катание, летом канатная дорога, прохлада и прогулки по хребту.",
      "A ski resort north of Dushanbe. Skiing in winter; cable car, cool air and ridge walks in summer.",
      "Истироҳатгоҳи лижаронӣ дар шимоли Душанбе. Зимистон лижаронӣ, тобистон роҳи канатӣ, ҳавои салқин ва сайругашт.")),
    ("nature", "khatlon", 38.3722, 69.3483, 910, 90, EASY, WARM,
     ("Нурекская ГЭС и водохранилище", "Nurek Dam and Reservoir", "Нерӯгоҳ ва обанбори Норак"),
     ("Одна из самых высоких плотин мира, около 300 метров, и горное водохранилище за ней. По воде ходят прогулочные катера.",
      "One of the world's tallest dams, about 300 metres, with a mountain reservoir behind it. Boats take visitors out on the water.",
      "Яке аз баландтарин сарбандҳои ҷаҳон, тақрибан 300 метр, ва обанбори кӯҳӣ дар паси он. Дар об қаиқҳои сайёҳӣ мегарданд.")),
    ("historical", "khatlon", 37.09857, 68.28499, 333, 90, OFFROAD, [SPRING, AUTUMN],
     ("Тахти-Сангин (Храм Окса)", "Takhti-Sangin (Temple of the Oxus)", "Тахти Сангин (Маъбади Окс)"),
     ("Руины эллинистического храма у слияния Вахша и Пянджа. Место в приграничной зоне: заранее уточните, нужен ли пропуск.",
      "Ruins of a Hellenistic temple where the Vakhsh meets the Panj. The site is in the border zone, so check in advance whether you need a permit.",
      "Харобаҳои маъбади эллинистӣ дар пайвастгоҳи Вахшу Панҷ. Ин ҷо минтақаи наздисарҳадӣ аст: пешакӣ фаҳмед, ки иҷозатнома лозим аст ё не.")),
    ("nature", "khatlon", 37.26357, 68.41865, 326, 240, OFFROAD, [SPRING, AUTUMN],
     ("Заповедник «Тигровая балка»", "Tigrovaya Balka Nature Reserve", "Мамнӯъгоҳи «Бешаи палангон»"),
     ("Тугайные леса вдоль Вахша, дом бухарского оленя. Объект Всемирного наследия ЮНЕСКО. Посещение согласуют с администрацией заповедника.",
      "Riverside tugay forests along the Vakhsh, home to the Bukhara deer, and a UNESCO World Heritage Site. Visits are arranged with the reserve administration.",
      "Ҷангалҳои тӯқайи соҳили Вахш, макони гавазни бухороӣ. Мероси ҷаҳонии ЮНЕСКО. Боздид бо маъмурияти мамнӯъгоҳ мувофиқа карда мешавад.")),
    ("nature", "khatlon", 37.72885, 69.64813, 1260, 240, HIKE, [SPRING],
     ("Соляная гора Ходжа-Мумин", "Khoja Mumin Salt Mountain", "Кӯҳи намаки Хоҷа Мӯъмин"),
     ("Огромный соляной купол среди равнины с пещерами и белыми склонами. Весной покрывается цветами.",
      "A huge salt dome rising from the plain, with caves and white slopes. In spring it is covered with flowers.",
      "Гунбази азими намакин дар миёни ҳамворӣ бо ғорҳо ва нишебиҳои сафед. Баҳорон бо гулҳо пӯшида мешавад.")),
    ("nature", "gbao", 37.47854, 71.5984, 2250, 90, EASY, [SPRING, SUMMER, AUTUMN],
     ("Памирский ботанический сад", "Pamir Botanical Garden", "Боғи ботаникии Помир"),
     ("Один из самых высокогорных ботанических садов мира. Стоит на террасе над Хорогом, с неё видны слияние рек и город.",
      "One of the highest botanical gardens in the world, on a terrace above Khorog with views of the town and the river confluence.",
      "Яке аз баландтарин боғҳои ботаникии ҷаҳон. Дар суфаи болои Хоруғ ҷойгир аст, аз он ҷо шаҳр ва пайвастгоҳи дарёҳо намоёнанд.")),
    ("hot_spring", "gbao", 37.20268, 71.53928, 2590, 90, EASY, WARM,
     ("Источник Гарм-Чашма", "Garm Chashma Hot Spring", "Чашмаи Гармчашма"),
     ("Горячая минеральная вода стекает по белым каскадам, которые сама же и построила. Купаются мужчины и женщины по очереди.",
      "Hot mineral water runs down white terraces it has built itself. Men and women bathe in turns.",
      "Оби гарми маъданӣ аз зинаҳои сафеде мерезад, ки худаш сохтааст. Мардону занон бо навбат оббозӣ мекунанд.")),
    ("hot_spring", "gbao", 36.98351, 72.26428, 3225, 75, OFFROAD, [SUMMER, AUTUMN],
     ("Источник Биби-Фатима", "Bibi Fatima Hot Spring", "Чашмаи Бибӣ Фотима"),
     ("Горячий источник в скальном гроте над крепостью Ямчун. Почитается как святое место, поэтому ведите себя уважительно.",
      "A hot spring in a rock grotto above Yamchun Fortress. It is revered as a holy place, so please be respectful.",
      "Чашмаи гарм дар ғори санглох болои қалъаи Ямчун. Ҷойи муқаддас ҳисоб меёбад, бинобар ин эҳтиромро риоя кунед.")),
    ("historical", "gbao", 37.00477, 72.37315, 2785, 60, OFFROAD, [SUMMER, AUTUMN],
     ("Буддийский комплекс Вранг", "Vrang Buddhist Complex", "Маҷмааи буддоии Вранг"),
     ("Ступенчатое сооружение, которое считают буддийской ступой, и пещерные кельи над Ваханской долиной.",
      "A stepped structure believed to be a Buddhist stupa, with cave cells above the Wakhan Valley.",
      "Иншооти зинадор, ки онро ступаи буддоӣ меҳисобанд, ва ҳуҷраҳои ғорӣ болои водии Вахон.")),
    ("nature", "gbao", 37.7830, 72.8000, 3720, 120, OFFROAD, [SUMMER],
     ("Озеро Яшилькуль", "Yashilkul Lake", "Кӯли Яшилкӯл"),
     ("Большое озеро в пустынной долине Восточного Памира. Рядом село Булункуль, одно из самых холодных мест страны.",
      "A large lake in a desert valley of the Eastern Pamirs. Nearby Bulunkul village is one of the coldest places in the country.",
      "Кӯли калон дар водии биёбонии Помири Шарқӣ. Дар наздикӣ деҳаи Булункӯл, яке аз хунуктарин ҷойҳои кишвар.")),
    ("culture", "gbao", 38.17095, 73.96688, 3610, 60, EASY, [SUMMER, AUTUMN],
     ("Мургаб", "Murghab", "Мурғоб"),
     ("Самый высокогорный райцентр страны и главная остановка Памирского тракта. Здесь базар в контейнерах, топливо и юрты в окрестностях.",
      "The country's highest district centre and the main stop on the Pamir Highway, with a container bazaar, fuel and yurt stays nearby.",
      "Баландтарин маркази ноҳиявии кишвар ва истгоҳи асосии шоҳроҳи Помир. Ин ҷо бозори контейнерӣ, сӯзишворӣ ва дар атроф юртаҳо ҳастанд.")),
    ("nature", "gbao", 38.56108, 73.59776, 4655, 20, OFFROAD, [SUMMER, AUTUMN],
     ("Перевал Ак-Байтал", "Ak-Baital Pass", "Ағбаи Оқбайтал"),
     ("Высшая точка Памирского тракта, 4655 метров. Не задерживайтесь надолго, если плохо себя чувствуете: лучшее лекарство от горной болезни — спуск.",
      "The highest point of the Pamir Highway at 4,655 metres. Do not linger if you feel unwell: the best cure for altitude sickness is descent.",
      "Баландтарин нуқтаи шоҳроҳи Помир, 4655 метр. Агар худро бад ҳис кунед, дер намонед: беҳтарин давои бемории кӯҳӣ фуромадан аст.")),
    ("nature", "gbao", 39.01252, 73.55996, 3960, 120, OFFROAD, [SUMMER, AUTUMN],
     ("Озеро Каракуль", "Karakul Lake", "Кӯли Қарокӯл"),
     ("Огромное солёное озеро в древнем метеоритном кратере почти на 4000 метрах. Точка указывает на село у берега.",
      "A vast salt lake in an ancient impact crater at almost 4,000 metres. The pin marks the village on its shore.",
      "Кӯли азими шӯр дар кратери қадимаи метеорит дар баландии қариб 4000 метр. Нуқта деҳаи соҳилиро нишон медиҳад.")),
]

# Готовые маршруты: названия, описания, регион, дни → [русское название места]
ROUTES = [
    (("Душанбе за один день", "Dushanbe in One Day", "Душанбе дар як рӯз"),
     ("Музеи, парк и главная площадь столицы. Почти всё рядом, хватит прогулки и пары коротких поездок на такси.",
      "Museums, a park and the main square. Almost everything is close: a walk and a couple of short taxi rides will do.",
      "Осорхонаҳо, боғ ва майдони асосии пойтахт. Қариб ҳама чиз наздик аст: сайри пиёда ва як-ду такси кофист."),
     "dushanbe",
     [["Национальный музей древностей", "Монумент Исмоила Сомони", "Парк Рудаки", "Национальный музей Таджикистана", "Дворец Кохи Навруз"]]),
    (("Согд и Фанские горы", "Sughd and the Fann Mountains", "Суғд ва кӯҳҳои Фон"),
     ("Пять дней от горных озёр к древним городам Шёлкового пути. Старт в Душанбе, финиш в Худжанде.",
      "Five days from mountain lakes to ancient Silk Road cities. Starts in Dushanbe and ends in Khujand.",
      "Панҷ рӯз аз кӯлҳои кӯҳӣ то шаҳрҳои қадимаи Роҳи Абрешим. Оғоз аз Душанбе, анҷом дар Хуҷанд."),
     "sugd",
     [["Озеро Искандеркуль"], ["Мавзолей Рудаки в Панджруде", "Древний Пенджикент"],
      ["Семь озёр (Маргузорские озёра)", "Саразм"], ["Холм Муг-Теппе в Истаравшане", "Мечеть Кок-Гумбаз"],
      ["Худжандская крепость", "Комплекс Шейха Муслихиддина", "Базар Панчшанбе", "Дворец Арбоб"]]),
    (("Памир и Вахан", "The Pamirs and Wakhan", "Помир ва Вахон"),
     ("Шесть дней из Хорога: горячие источники, крепости Вахана и высокогорные озёра. Высота растёт постепенно. Нужны внедорожник и пропуск в ГБАО.",
      "Six days from Khorog: hot springs, Wakhan fortresses and high-altitude lakes, with a gradual climb. You need a 4x4 and a GBAO permit.",
      "Шаш рӯз аз Хоруғ: чашмаҳои гарм, қалъаҳои Вахон ва кӯлҳои баландкӯҳ. Баландӣ тадриҷан меафзояд. Мошини роҳнагард ва иҷозатномаи ВМКБ лозим аст."),
     "gbao",
     [["Памирский ботанический сад"], ["Источник Гарм-Чашма", "Крепость Каахка"],
      ["Крепость Ямчун", "Источник Биби-Фатима", "Буддийский комплекс Вранг"], ["Озеро Яшилькуль"],
      ["Мургаб"], ["Перевал Ак-Байтал", "Озеро Каракуль"]]),
]

# Меньше 20 км до Афганистана (измерено по границе OpenStreetMap 24.12.2026).
NEAR_BORDER = [
    "Крепость Каахка", "Тахти-Сангин (Храм Окса)", "Буддийский комплекс Вранг", "Крепость Ямчун", "Источник Биби-Фатима",
    "Источник Гарм-Чашма", "Памирский ботанический сад", "Заповедник «Тигровая балка»", "Соляная гора Ходжа-Мумин",
]


class Command(BaseCommand):
    help = "Наполняет базу местами по всем регионам Таджикистана и готовыми маршрутами."

    @transaction.atomic
    def handle(self, *args, **options):
        call_command("seed_historical_places", stdout=self.stdout)
        for code, ru, en, tg, position in CATEGORIES:
            PlaceCategory.objects.get_or_create(
                code=code, defaults={"name_ru": ru, "name_en": en, "name_tg": tg, "position": position},
            )
        categories = {c.code: c for c in PlaceCategory.objects.all()}
        regions = {r.code: r for r in Region.objects.all()}
        created_places = 0
        for category, region, lat, lng, elevation, minutes, access, seasons, names, descriptions in PLACES:
            _, created = Place.objects.get_or_create(
                name_ru=names[0],
                defaults={
                    "name_en": names[1], "name_tg": names[2],
                    "description_ru": descriptions[0], "description_en": descriptions[1],
                    "description_tg": descriptions[2],
                    "category": categories[category], "region": regions[region],
                    "latitude": lat, "longitude": lng, "elevation_m": elevation,
                    "visit_minutes": minutes, "access_difficulty": access, "recommended_seasons": seasons,
                    "moderation_status": Place.ModerationStatus.PUBLISHED,
                },
            )
            created_places += created
        Place.objects.filter(name_ru__in=NEAR_BORDER).update(near_border=True)
        created_routes = sum(self._create_route(*route, regions) for route in ROUTES)
        self.stdout.write(self.style.SUCCESS(f"Новых мест: {created_places}, новых маршрутов: {created_routes}"))

    def _create_route(self, names, descriptions, region, days, regions):
        route, created = Route.objects.get_or_create(
            name_ru=names[0],
            defaults={
                "name_en": names[1], "name_tg": names[2],
                "description_ru": descriptions[0], "description_en": descriptions[1],
                "description_tg": descriptions[2],
                "region": regions[region], "duration_days": len(days),
                "moderation_status": Route.ModerationStatus.PUBLISHED,
            },
        )
        if created:
            for day, stops in enumerate(days, start=1):
                for order, name in enumerate(stops):
                    place = Place.objects.get(name_ru=name)
                    RouteStop.objects.create(route=route, place=place, day=day, order=order, minutes=place.visit_minutes)
        return created

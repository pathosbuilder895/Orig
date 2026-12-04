# ruff: noqa: E501  (long literals: abstracts and source records)
"""Fixed text for the document-parts test set: who "wrote" each paper, its
title, abstract, headings and sources.

The prose of every paper is the author's own (``validation/public_authors``);
everything here is the apparatus around it, written for this test set. The
students, teachers and institutions are invented. The cited books are real
works; the journal articles and web pages are invented, and their DOIs use
the 10.5555 example prefix so none can point at a real article.
"""

from __future__ import annotations

# Authors whose corpus has at least five ``*part_0*.txt`` files: the same nine
# as validation/diagnostics/document_parts_2026-11-18.
AUTHORS = [
    "augustine", "boethius", "chesterton", "douglass", "edwards",
    "james", "kempis", "mill", "newman",
]  # fmt: skip

# The fixed hold-out. Drawn once with
# ``sorted(random.Random(20261120).sample(sorted(AUTHORS), 3))`` and committed
# here, so the split is a list, not a re-draw.
SPLIT = {
    "dev": ["augustine", "boethius", "douglass", "edwards", "james", "newman"],
    "holdout": ["chesterton", "kempis", "mill"],
    # Three writers the quotation work never touched: new text for any tuning.
    "fresh": ["emerson", "thoreau", "franklin"],
}

INSTITUTION = "Westfield College"
SEMINARY = "Northfield Theological Seminary"
CITY = "Grand Rapids, Michigan"

META = {
    "augustine": {
        "student": ("Maya", "Okafor"),
        "teacher": ("Dr.", "Ruth", "Calloway"),
        "course": "THEO 215: Christian Spirituality",
        "department": "Department of Theology",
        "name": "Augustine",
        "title": "The Senses and the Soul: Temptation and Attention in Ordinary Life",
        "short": "THE SENSES AND THE SOUL",
        "headings": [
            "The Ear and the Psalms",
            "The Lust of the Eyes",
            "Curiosity and Daily Distraction",
        ],
        "keywords": ["Augustine", "temptation", "the senses", "curiosity", "attention"],
        "abstract": (
            "This paper examines how ordinary sensory pleasures become occasions of temptation for a "
            "soul that is trying to attend to God. It begins with the use of music in public worship, "
            "weighing the danger that the beauty of a melody will be loved for itself against the "
            "benefit that sung psalms bring to weaker believers who are moved to devotion by them. It "
            "then turns to the eyes, which delight in form, colour, and light, and asks how a person can "
            "enjoy created beauty without allowing it to occupy the place that belongs to its Maker. A "
            "further section distinguishes pleasure from curiosity, the restless desire to see and know "
            "things for the sake of the experience alone, and shows that curiosity draws people even "
            "toward sights that disgust them. The paper argues that these temptations are not defeated "
            "once and for all but must be watched daily, because small distractions in conversation, "
            "reading, and even prayer continually pull the attention away. It concludes that honest "
            "self-examination, rather than a confident claim of victory, is the appropriate response "
            "to such temptations."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Augustine", "")],
                "title": "Confessions",
                "translator": "Henry Chadwick",
                "publisher": "Oxford University Press",
                "city": "Oxford",
                "year": 1991,
                "short": "Confessions",
            },
            {
                "type": "book",
                "authors": [("Brown", "Peter")],
                "title": "Augustine of Hippo: A Biography",
                "edition": "Rev. ed.",
                "publisher": "University of California Press",
                "city": "Berkeley",
                "year": 2000,
                "short": "Augustine of Hippo",
            },
            {
                "type": "book",
                "authors": [("O'Donnell", "James J.")],
                "title": "Augustine: A New Biography",
                "publisher": "Ecco",
                "city": "New York",
                "year": 2005,
                "short": "Augustine",
            },
            {
                "type": "book",
                "authors": [("Harrison", "Carol")],
                "title": "Augustine: Christian Truth and Fractured Humanity",
                "publisher": "Oxford University Press",
                "city": "Oxford",
                "year": 2000,
                "short": "Christian Truth",
            },
        ],
    },
    "boethius": {
        "student": ("Daniel", "Whitcombe"),
        "teacher": ("Professor", "Alan", "Merriweather"),
        "course": "PHIL 230: Medieval Philosophy",
        "department": "Department of Philosophy",
        "name": "Boethius",
        "title": "Fortune, Virtue, and the Problem of Chance",
        "short": "FORTUNE, VIRTUE, AND CHANCE",
        "headings": ["Adversity as Opportunity", "Defining Chance", "The Meeting of Causes"],
        "keywords": ["Boethius", "fortune", "providence", "chance", "virtue"],
        "abstract": (
            "This paper considers two related questions about human life under providence: how a wise "
            "person should regard misfortune, and whether anything in the world happens by chance. The "
            "first part argues that adversity is not an evil to be resented but a test that gives virtue "
            "its opportunity, in the same way that a battle gives a soldier the occasion for courage. "
            "The labours of Hercules are read as an example of strength that wins its reward through "
            "hardship rather than in spite of it. The second part takes up the definition of chance. If "
            "chance means an event produced by random motion with no cause at all, the paper maintains "
            "that there is no such thing, since nothing comes from nothing and every event falls within "
            "an ordered whole. What people call chance is better described as the unforeseen meeting of "
            "causes that each act for their own ends, as when a farmer digging his field finds buried "
            "gold. The paper concludes that chance, rightly understood, is compatible with order and "
            "does not threaten the government of the world."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Boethius", "")],
                "title": "The Consolation of Philosophy",
                "translator": "Victor Watts",
                "edition": "Rev. ed.",
                "publisher": "Penguin",
                "city": "London",
                "year": 1999,
                "short": "Consolation",
            },
            {
                "type": "book",
                "authors": [("Chadwick", "Henry")],
                "title": "Boethius: The Consolations of Music, Logic, Theology, and Philosophy",
                "publisher": "Clarendon Press",
                "city": "Oxford",
                "year": 1981,
                "short": "Boethius",
            },
            {
                "type": "book",
                "authors": [("Marenbon", "John")],
                "title": "Boethius",
                "publisher": "Oxford University Press",
                "city": "New York",
                "year": 2003,
                "short": "Boethius",
            },
            {
                "type": "book",
                "authors": [("Relihan", "Joel C.")],
                "title": "The Prisoner's Philosophy: Life and Death in Boethius's Consolation",
                "publisher": "University of Notre Dame Press",
                "city": "Notre Dame, IN",
                "year": 2007,
                "short": "Prisoner's Philosophy",
            },
        ],
    },
    "chesterton": {
        "student": ("Grace", "Lindqvist"),
        "teacher": ("Dr.", "Samuel", "Achebe"),
        "course": "REL 240: Religion and Modern Thought",
        "department": "Department of Religion",
        "name": "Chesterton",
        "title": "Personality and Love: Why Christian Art Looks Outward",
        "short": "PERSONALITY AND LOVE",
        "headings": [
            "Two Images of the Saint",
            "The Doctrine of the Universal Self",
            "Separation and Liberty",
        ],
        "keywords": ["Chesterton", "personality", "religious art", "pantheism", "liberty"],
        "abstract": (
            "This paper asks why Christian and Buddhist religious art present such different ideals of "
            "holiness, and argues that the difference reflects opposing views of personality. The Gothic "
            "saint is shown with open, astonished eyes, while the Buddhist sage is shown with eyes closed "
            "in inward repose. Starting from this contrast, the paper examines the claim, popular among "
            "some modern writers, that all religions teach one doctrine of a universal self in which the "
            "boundaries between persons disappear. It argues that such a doctrine cannot ground love of "
            "neighbour, because love requires someone other than oneself to love. Christianity, on this "
            "reading, rejoices that the world has been divided into distinct living persons, and that "
            "division is the condition of both charity and liberty. The paper then follows the political "
            "consequences of the two positions, suggesting that a theology which distinguishes God from "
            "the world also distinguishes good rulers from bad ones, and so supplies a reason to resist "
            "tyranny. It concludes that the outward gaze of the Christian saint expresses a philosophy "
            "of separation that makes wonder, love, and freedom possible."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Chesterton", "G. K.")],
                "title": "Orthodoxy",
                "publisher": "Ignatius Press",
                "city": "San Francisco",
                "year": 1995,
                "short": "Orthodoxy",
            },
            {
                "type": "book",
                "authors": [("Ker", "Ian")],
                "title": "G. K. Chesterton: A Biography",
                "publisher": "Oxford University Press",
                "city": "Oxford",
                "year": 2011,
                "short": "Chesterton",
            },
            {
                "type": "book",
                "authors": [("Nichols", "Aidan")],
                "title": "G. K. Chesterton, Theologian",
                "publisher": "Sophia Institute Press",
                "city": "Manchester, NH",
                "year": 2009,
                "short": "Chesterton, Theologian",
            },
            {
                "type": "book",
                "authors": [("Besant", "Annie")],
                "title": "Esoteric Christianity",
                "publisher": "Theosophical Publishing Society",
                "city": "London",
                "year": 1901,
                "short": "Esoteric Christianity",
            },
        ],
    },
    "douglass": {
        "student": ("Marcus", "Bell"),
        "teacher": ("Professor", "Joan", "Whitfield"),
        "course": "HIST 318: Slavery and Freedom in America",
        "department": "Department of History",
        "name": "Douglass",
        "title": "Power Without Pity: The Slaveholder's Character Under Slavery",
        "short": "POWER WITHOUT PITY",
        "headings": [
            "First Impressions of the Master",
            "The Refusal to Intervene",
            "The System and the Self",
        ],
        "keywords": ["Douglass", "slavery", "slaveholders", "narrative", "moral character"],
        "abstract": (
            "This paper examines the character of a slaveholder as it appears to an enslaved child and "
            "argues that the cruelty of slavery cannot be explained by the personal temperament of "
            "individual masters alone. It begins with the narrator's early impressions of his old master, "
            "a man who at first seemed mild and who later appeared troubled, restless, and given to fits "
            "of anger. The central episode is the master's refusal to protect a young woman who had been "
            "brutally beaten by an overseer, a refusal that first opened the narrator's eyes to the moral "
            "condition of the plantation. The paper considers several possible explanations for this "
            "indifference and concludes that it followed from the logic of the system itself, which "
            "required the master to uphold the overseer's authority whatever the cost to the enslaved. "
            "It further argues that slaveholding gradually hardened those who practised it, so that "
            "ordinary feelings of compassion were suppressed in order to preserve control. The paper "
            "closes by suggesting that the narrative's attention to the master's inner unhappiness "
            "strengthens rather than softens its indictment of slavery."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Douglass", "Frederick")],
                "title": "My Bondage and My Freedom",
                "editor": "John David Smith",
                "publisher": "Penguin",
                "city": "New York",
                "year": 2003,
                "short": "My Bondage",
            },
            {
                "type": "book",
                "authors": [("Blight", "David W.")],
                "title": "Frederick Douglass: Prophet of Freedom",
                "publisher": "Simon & Schuster",
                "city": "New York",
                "year": 2018,
                "short": "Prophet of Freedom",
            },
            {
                "type": "book",
                "authors": [("McFeely", "William S.")],
                "title": "Frederick Douglass",
                "publisher": "W. W. Norton",
                "city": "New York",
                "year": 1991,
                "short": "Douglass",
            },
            {
                "type": "book",
                "authors": [("Preston", "Dickson J.")],
                "title": "Young Frederick Douglass: The Maryland Years",
                "publisher": "Johns Hopkins University Press",
                "city": "Baltimore",
                "year": 1980,
                "short": "Young Frederick Douglass",
            },
        ],
    },
    "edwards": {
        "student": ("Hannah", "Price"),
        "teacher": ("Dr.", "Peter", "Vance"),
        "course": "HOMI 520: Preaching and Public Life",
        "department": "Department of Homiletics",
        "name": "Edwards",
        "title": "A Strong Rod Broken: Rulers, Providence, and Public Grief",
        "short": "A STRONG ROD BROKEN",
        "headings": [
            "Qualities of a Strong Rod",
            "The Loss of Rulers as Judgment",
            "Government and the Common Good",
        ],
        "keywords": [
            "Jonathan Edwards",
            "funeral sermon",
            "civil rulers",
            "providence",
            "public life",
        ],
        "abstract": (
            "This paper studies a funeral sermon on the death of a civil ruler and the account of public "
            "authority it develops. The sermon describes the qualities that make a ruler a strong rod: "
            "strong reason and discernment, a generous public spirit, firm integrity in the exercise of "
            "justice, and circumstances such as education and reputation that give a ruler advantage to "
            "act for the common good. It then argues that when such a ruler is removed by death, the loss "
            "is a judgment of God on the people and a proper occasion for mourning. The paper traces the "
            "reasons the sermon gives for this claim, including the dependence of a community's "
            "prosperity on its rulers, the example of the reign of Solomon, and the role of government "
            "in defending a society from both outward enemies and inward discord. Special attention is "
            "given to the analogy between the family and the commonwealth, which the sermon uses to show "
            "that order and authority are natural to human life. The paper concludes that the sermon "
            "joins a theology of providence to a practical political argument for honouring able public "
            "servants."
        ),
        "sources": [
            {
                "type": "chapter",
                "authors": [("Edwards", "Jonathan")],
                "title": "A Strong Rod Broken and Withered",
                "book": "Sermons and Discourses, 1743-1758",
                "editor": "Wilson H. Kimnach",
                "pages": "312-336",
                "publisher": "Yale University Press",
                "city": "New Haven",
                "year": 2003,
                "short": "Strong Rod",
            },
            {
                "type": "book",
                "authors": [("Marsden", "George M.")],
                "title": "Jonathan Edwards: A Life",
                "publisher": "Yale University Press",
                "city": "New Haven",
                "year": 2003,
                "short": "Jonathan Edwards",
            },
            {
                "type": "book",
                "authors": [("McDermott", "Gerald R.")],
                "title": "One Holy and Happy Society: The Public Theology of Jonathan Edwards",
                "publisher": "Pennsylvania State University Press",
                "city": "University Park, PA",
                "year": 1992,
                "short": "One Holy and Happy Society",
            },
            {
                "type": "book",
                "authors": [("Stout", "Harry S.")],
                "title": "The New England Soul: Preaching and Religious Culture in Colonial New England",
                "publisher": "Oxford University Press",
                "city": "New York",
                "year": 1986,
                "short": "New England Soul",
            },
        ],
    },
    "james": {
        "student": ("Theo", "Ramirez"),
        "teacher": ("Dr.", "Ingrid", "Solberg"),
        "course": "PSYC 342: Psychology of Religion",
        "department": "Department of Psychology",
        "name": "James",
        "title": "Light, Automatism, and Joy in the Conversion Crisis",
        "short": "THE CONVERSION CRISIS",
        "headings": ["Automatisms at Revivals", "Photisms", "The Ecstasy of Happiness"],
        "keywords": [
            "William James",
            "conversion",
            "automatism",
            "religious experience",
            "revivals",
        ],
        "abstract": (
            "This paper examines several features of sudden religious conversion as they are described "
            "in first-person testimony and interpreted by a psychological observer. It first considers "
            "motor automatisms, the involuntary falling, trembling, and crying out that accompanied "
            "revival meetings and were once taken as proofs of supernatural power. It then turns to "
            "sensory automatisms, especially the luminous visions or photisms that many converts report, "
            "ranging from a vague brightness to an overwhelming light that seems to fill the room. A "
            "third section discusses the sense of release and the ecstasy of happiness that frequently "
            "follows the crisis, drawing on several detailed accounts. Throughout, the paper argues that "
            "these phenomena are best understood as expressions of a mental condition in which emotion "
            "that has been long resisted suddenly takes control, and that their psychological "
            "explanation does not by itself settle the question of their value. The paper concludes "
            "that the significance of conversion should be judged by its fruits in the later life of "
            "the convert rather than by the strangeness of its accompanying experiences."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("James", "William")],
                "title": "The Varieties of Religious Experience: A Study in Human Nature",
                "publisher": "Penguin",
                "city": "New York",
                "year": 1982,
                "short": "Varieties",
            },
            {
                "type": "book",
                "authors": [("Taves", "Ann")],
                "title": "Fits, Trances, and Visions: Experiencing Religion and Explaining Experience from Wesley to James",
                "publisher": "Princeton University Press",
                "city": "Princeton",
                "year": 1999,
                "short": "Fits, Trances, and Visions",
            },
            {
                "type": "book",
                "authors": [("Taylor", "Charles")],
                "title": "Varieties of Religion Today: William James Revisited",
                "publisher": "Harvard University Press",
                "city": "Cambridge, MA",
                "year": 2002,
                "short": "Varieties of Religion Today",
            },
            {
                "type": "book",
                "authors": [("Leuba", "James H.")],
                "title": "The Psychology of Religious Mysticism",
                "publisher": "Kegan Paul",
                "city": "London",
                "year": 1925,
                "short": "Religious Mysticism",
            },
        ],
    },
    "kempis": {
        "student": ("Clare", "Donnelly"),
        "teacher": ("Rev. Dr.", "Martin", "Hale"),
        "course": "SPIR 501: Classics of Christian Devotion",
        "department": "Department of Spiritual Theology",
        "name": "Thomas a Kempis",
        "title": "Unworthy Guests: Humility and Trust Before the Sacrament",
        "short": "UNWORTHY GUESTS",
        "headings": ["The Lowly Gate", "Trust in God Alone", "The Invitation to the Sacrament"],
        "keywords": ["Thomas a Kempis", "humility", "devotion", "Eucharist", "trust"],
        "abstract": (
            "This paper explores a sequence of devotional reflections on humility, trust in God, and "
            "preparation for Holy Communion. It begins with the warning that those who argue about who is "
            "greatest in heaven may not be worthy to be counted among the least, and with the claim that "
            "the low gate of the kingdom admits only those who humble themselves like children. The paper "
            "then considers a prayer in which every earthly comfort, including friends, counsellors, and "
            "books, is judged weak and unstable apart from God, who alone is the end of all good. The "
            "final and longest section examines the invitation to the sacrament, in which the believer "
            "hears the words of Christ calling the weary to be refreshed and responds with a sense of "
            "deep unworthiness. Comparisons with Noah building the ark and Moses preparing the ark of the "
            "covenant sharpen this contrast between the care of holy men and the carelessness of the "
            "ordinary believer. The paper argues that the text holds confidence and fear together, "
            "encouraging approach to the sacrament precisely by insisting that no one is worthy of it."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Thomas a Kempis", "")],
                "title": "The Imitation of Christ",
                "translator": "William C. Creasy",
                "publisher": "Ave Maria Press",
                "city": "Notre Dame, IN",
                "year": 1989,
                "short": "Imitation",
            },
            {
                "type": "book",
                "authors": [("Van Engen", "John")],
                "title": "Sisters and Brothers of the Common Life: The Devotio Moderna and the World of the Later Middle Ages",
                "publisher": "University of Pennsylvania Press",
                "city": "Philadelphia",
                "year": 2008,
                "short": "Sisters and Brothers",
            },
            {
                "type": "book",
                "authors": [("Post", "R. R.")],
                "title": "The Modern Devotion: Confrontation with Reformation and Humanism",
                "publisher": "Brill",
                "city": "Leiden",
                "year": 1968,
                "short": "Modern Devotion",
            },
            {
                "type": "book",
                "authors": [("von Habsburg", "Maximilian")],
                "title": "Catholic and Protestant Translations of the Imitatio Christi, 1425-1650",
                "publisher": "Ashgate",
                "city": "Farnham",
                "year": 2011,
                "short": "Translations",
            },
        ],
    },
    "mill": {
        "student": ("Jordan", "Reyes"),
        "teacher": ("Professor", "Ellen", "Hartley"),
        "course": "PHIL 210: Moral and Political Philosophy",
        "department": "Department of Philosophy",
        "name": "Mill",
        "title": "Harm, Trade, and Prevention: Applying the Liberty Principle",
        "short": "APPLYING THE LIBERTY PRINCIPLE",
        "headings": [
            "The Limits of the Harm Principle",
            "Trade as a Social Act",
            "Poisons and Prevention",
        ],
        "keywords": ["Mill", "liberty", "harm principle", "free trade", "prevention"],
        "abstract": (
            "This paper applies the principle that society may interfere with individual conduct only to "
            "prevent harm to others to several practical questions of policy. It begins by restating the "
            "two maxims of the principle and then argues that harm to others, while necessary to justify "
            "interference, is not always sufficient, since competition in trade, examinations, and "
            "employment regularly disappoints some people without wronging them. The paper next "
            "considers trade as a social act and defends free trade on grounds of efficiency rather than "
            "individual liberty, noting that restrictions on trade raise questions of liberty only where "
            "they limit what buyers may obtain. The central section examines the sale of poisons as a "
            "test case for the preventive functions of government. It distinguishes legitimate "
            "precautions, such as labelling and the recording of sales, from prohibitions that would "
            "burden the many in order to obstruct the few. The paper concludes that the liberty "
            "principle does not decide every case mechanically but provides a reliable guide for "
            "weighing public safety against individual choice."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Mill", "John Stuart")],
                "title": "On Liberty",
                "editor": "Elizabeth Rapaport",
                "publisher": "Hackett",
                "city": "Indianapolis",
                "year": 1978,
                "short": "On Liberty",
            },
            {
                "type": "book",
                "authors": [("Gray", "John")],
                "title": "Mill on Liberty: A Defence",
                "edition": "2nd ed.",
                "publisher": "Routledge",
                "city": "London",
                "year": 1996,
                "short": "Mill on Liberty",
            },
            {
                "type": "book",
                "authors": [("Riley", "Jonathan")],
                "title": "Routledge Philosophy Guidebook to Mill on Liberty",
                "publisher": "Routledge",
                "city": "London",
                "year": 1998,
                "short": "Guidebook",
            },
            {
                "type": "book",
                "authors": [("Berlin", "Isaiah")],
                "title": "Four Essays on Liberty",
                "publisher": "Oxford University Press",
                "city": "Oxford",
                "year": 1969,
                "short": "Four Essays",
            },
        ],
    },
    "newman": {
        "student": ("Samuel", "Osei"),
        "teacher": ("Dr.", "Laura", "Brennan"),
        "course": "EDUC 410: Philosophy of Higher Education",
        "department": "Department of Education",
        "name": "Newman",
        "title": "Knowledge as Its Own End: The Circle of the Sciences",
        "short": "KNOWLEDGE AS ITS OWN END",
        "headings": ["The Circle of the Sciences", "The Question of Use", "Liberal Knowledge"],
        "keywords": ["Newman", "university", "liberal education", "knowledge", "curriculum"],
        "abstract": (
            "This paper considers the claim that a university should teach the whole circle of "
            "knowledge, and examines what students gain from studying in such a place even when they "
            "pursue only a few subjects themselves. It argues that because all branches of knowledge are "
            "connected, each science has its meaning altered by its relation to the others, much as a "
            "colour changes its shade according to the colours placed beside it. A student who lives "
            "among teachers of many disciplines therefore acquires a sense of proportion and a habit of "
            "mind that no single subject could provide. The paper then turns to the practical objection "
            "that such learning is of no use. In reply, it defends the view that liberal knowledge is an "
            "end sufficient in itself, desirable for its own sake and not merely as a means to "
            "professional skill or material gain. It concludes that the cultivation of the intellect is "
            "a real and tangible good, and that the value of a university education should be measured "
            "by the formation of the mind it produces rather than by its immediate applications."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Newman", "John Henry")],
                "title": "The Idea of a University",
                "editor": "Frank M. Turner",
                "publisher": "Yale University Press",
                "city": "New Haven",
                "year": 1996,
                "short": "Idea of a University",
            },
            {
                "type": "book",
                "authors": [("Ker", "Ian")],
                "title": "John Henry Newman: A Biography",
                "publisher": "Oxford University Press",
                "city": "Oxford",
                "year": 1988,
                "short": "Newman",
            },
            {
                "type": "book",
                "authors": [("MacIntyre", "Alasdair")],
                "title": "God, Philosophy, Universities: A Selective History of the Catholic Philosophical Tradition",
                "publisher": "Rowman & Littlefield",
                "city": "Lanham, MD",
                "year": 2009,
                "short": "God, Philosophy, Universities",
            },
            {
                "type": "book",
                "authors": [("Pelikan", "Jaroslav")],
                "title": "The Idea of the University: A Reexamination",
                "publisher": "Yale University Press",
                "city": "New Haven",
                "year": 1992,
                "short": "Idea of the University",
            },
        ],
    },
    "emerson": {
        "student": ("Hannah", "Lindqvist"),
        "teacher": ("Professor", "Gerald", "Ashworth"),
        "course": "ENGL 320: American Literature",
        "department": "Department of English",
        "name": "Emerson",
        "title": "Trusting the Self and Paying the Price: Two Emersonian Laws",
        "short": "TRUSTING THE SELF AND PAYING THE PRICE",
        "headings": ["The Authority of the Self", "The Law of Compensation", "Character and Consequence"],
        "keywords": ["Emerson", "self-reliance", "compensation", "character", "conscience"],
        "abstract": (
            "This paper reads two of Emerson's essays together and asks how his call to trust the self "
            "fits with his claim that every gain is paid for by a loss. The first part considers what it "
            "means to treat one's own conviction as the final authority and why Emerson thinks "
            "conformity quietly costs a person his own mind. The second part turns to compensation, the "
            "teaching that nature balances every advantage with a charge, and shows that Emerson "
            "applies it to wealth, to power, and to wrongdoing alike. The paper argues that the two "
            "essays do not conflict: the self that is worth trusting is the one that accepts the "
            "settled order of consequences. It concludes that Emerson's moral vision depends on "
            "character rather than on reward, and that he offers a demanding but coherent account of "
            "independence."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Emerson", "Ralph Waldo")],
                "title": "Essays: First Series",
                "publisher": "James Munroe",
                "city": "Boston",
                "year": 1841,
                "short": "Essays",
            },
            {
                "type": "book",
                "authors": [("Richardson", "Robert D., Jr.")],
                "title": "Emerson: The Mind on Fire",
                "publisher": "University of California Press",
                "city": "Berkeley",
                "year": 1995,
                "short": "Mind on Fire",
            },
        ],
    },
    "thoreau": {
        "student": ("Marcus", "Delaney"),
        "teacher": ("Dr.", "Elena", "Vasquez"),
        "course": "HIST 340: Nineteenth-Century America",
        "department": "Department of History",
        "name": "Thoreau",
        "title": "Conscience and the State: Thoreau on Obedience and Reform",
        "short": "CONSCIENCE AND THE STATE",
        "headings": ["The Duty to Resist", "The Case of Captain Brown", "Walking and Work"],
        "keywords": ["Thoreau", "conscience", "civil disobedience", "reform", "slavery"],
        "abstract": (
            "This paper examines how Thoreau relates the duty of a private person to the demands of "
            "an unjust government. It begins with his argument that a citizen does not give up his "
            "conscience to the legislator, and that the right to withdraw support from a state "
            "that enforces slavery follows from this. A second section studies his defence of John "
            "Brown, in which he sets the judgment of conscience against the judgment of newspapers "
            "and public officers. A final section looks at his essays on walking and on work, which "
            "show what kind of life he thought a free person ought to lead. The paper argues that "
            "Thoreau's politics cannot be separated from his account of the examined and "
            "independent life, and that his refusal of the state rests on a positive picture of "
            "what a person owes to his own best convictions."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Thoreau", "Henry David")],
                "title": "Reform Papers",
                "editor": "Wendell Glick",
                "publisher": "Princeton University Press",
                "city": "Princeton",
                "year": 1973,
                "short": "Reform Papers",
            },
            {
                "type": "book",
                "authors": [("Richardson", "Robert D., Jr.")],
                "title": "Henry Thoreau: A Life of the Mind",
                "publisher": "University of California Press",
                "city": "Berkeley",
                "year": 1986,
                "short": "Life of the Mind",
            },
        ],
    },
    "franklin": {
        "student": ("Priya", "Raman"),
        "teacher": ("Professor", "Neil", "Hargrove"),
        "course": "HIST 210: Colonial and Revolutionary America",
        "department": "Department of History",
        "name": "Franklin",
        "title": "Industry and Self-Improvement in Franklin's Autobiography",
        "short": "INDUSTRY AND SELF-IMPROVEMENT",
        "headings": ["A Printer's Beginnings", "The Plan for Virtue", "Public Spirit"],
        "keywords": ["Franklin", "autobiography", "industry", "virtue", "Philadelphia"],
        "abstract": (
            "This paper studies how Franklin presents his own rise in the Autobiography and what "
            "habits he names as its cause. It begins with his early years as a printer's apprentice, "
            "where reading and writing practice formed his style and his ambition. A second section "
            "treats his plan for moral improvement, in which he set himself a list of virtues and "
            "kept a daily account of his failures. A final section considers his projects for the "
            "common good, such as the library and the fire company, and asks how far he saw private "
            "industry and public service as one effort. The paper argues that Franklin writes his "
            "life as an example for a young reader, and that the book's plain manner is part of "
            "its argument that improvement is open to anyone willing to keep a steady method."
        ),
        "sources": [
            {
                "type": "book",
                "authors": [("Franklin", "Benjamin")],
                "title": "Autobiography and Other Writings",
                "editor": "Ormond Seavey",
                "publisher": "Oxford University Press",
                "city": "Oxford",
                "year": 1993,
                "short": "Autobiography",
            },
            {
                "type": "book",
                "authors": [("Isaacson", "Walter")],
                "title": "Benjamin Franklin: An American Life",
                "publisher": "Simon & Schuster",
                "city": "New York",
                "year": 2003,
                "short": "An American Life",
            },
        ],
    },
}

# Shared sources, drawn from deterministically per paper. Articles carry DOIs
# (10.5555 example prefix); web pages carry URLs and no date ("n.d.").
POOL = [
    {
        "type": "book",
        "authors": [("Booth", "Wayne C."), ("Colomb", "Gregory G."), ("Williams", "Joseph M.")],
        "title": "The Craft of Research",
        "edition": "4th ed.",
        "publisher": "University of Chicago Press",
        "city": "Chicago",
        "year": 2016,
        "short": "Craft of Research",
    },
    {
        "type": "article",
        "authors": [("Hollis", "Margaret A.")],
        "title": "Reading Historical Sources in the Undergraduate Classroom",
        "journal": "Journal of Humanities Pedagogy",
        "volume": 14,
        "issue": 2,
        "pages": "115-132",
        "year": 2019,
        "doi": "10.5555/jhp.2019.0142",
        "short": "Reading Historical Sources",
    },
    {
        "type": "web",
        "title": "Guide to Reading Primary Sources",
        "site": "Center for Historical Reading",
        "url": "https://www.example.org/guides/primary-sources",
        "short": "Guide to Reading Primary Sources",
    },
    {
        "type": "book",
        "authors": [("MacIntyre", "Alasdair")],
        "title": "After Virtue: A Study in Moral Theory",
        "edition": "3rd ed.",
        "publisher": "University of Notre Dame Press",
        "city": "Notre Dame, IN",
        "year": 2007,
        "short": "After Virtue",
    },
    {
        "type": "article",
        "authors": [("Adeyemi", "Tunde"), ("Moss", "Sarah K.")],
        "title": "Primary Texts and Student Argument",
        "journal": "Teaching Philosophy Today",
        "volume": 8,
        "issue": 1,
        "pages": "44-61",
        "year": 2021,
        "doi": "10.5555/tpt.2021.0081",
        "short": "Primary Texts",
    },
    {
        "type": "book",
        "authors": [("Taylor", "Charles")],
        "title": "A Secular Age",
        "publisher": "Belknap Press of Harvard University Press",
        "city": "Cambridge, MA",
        "year": 2007,
        "short": "Secular Age",
    },
    {
        "type": "web",
        "title": "Citing Classical and Medieval Texts",
        "site": "Northfield Seminary Library",
        "url": "https://library.example.edu/guides/classical-texts",
        "short": "Citing Classical and Medieval Texts",
    },
    {
        "type": "book",
        "authors": [("Hadot", "Pierre")],
        "title": "Philosophy as a Way of Life",
        "translator": "Michael Chase",
        "publisher": "Blackwell",
        "city": "Oxford",
        "year": 1995,
        "short": "Philosophy as a Way of Life",
    },
    {
        "type": "article",
        "authors": [("Whitaker", "Lena")],
        "title": "Devotion and Argument in Early Modern Prose",
        "journal": "Studies in Religious Rhetoric",
        "volume": 22,
        "issue": 4,
        "pages": "301-320",
        "year": 2017,
        "doi": "10.5555/srr.2017.0224",
        "short": "Devotion and Argument",
    },
    {
        "type": "book",
        "authors": [("Williams", "Bernard")],
        "title": "Ethics and the Limits of Philosophy",
        "publisher": "Harvard University Press",
        "city": "Cambridge, MA",
        "year": 1985,
        "short": "Ethics and the Limits",
    },
    {
        "type": "web",
        "title": "Writing About Historical Texts",
        "site": "The Writing Center, Westfield College",
        "url": "https://writing.example.edu/handouts/historical-texts",
        "short": "Writing About Historical Texts",
    },
    {
        "type": "article",
        "authors": [("Novak", "Peter J.")],
        "title": "Moral Psychology and the History of Ideas",
        "journal": "Review of Ethics and Culture",
        "volume": 31,
        "issue": 1,
        "pages": "77-98",
        "year": 2020,
        "doi": "10.5555/rec.2020.0311",
        "short": "Moral Psychology",
    },
    {
        "type": "book",
        "authors": [("Murdoch", "Iris")],
        "title": "The Sovereignty of Good",
        "publisher": "Routledge",
        "city": "London",
        "year": 1970,
        "short": "Sovereignty of Good",
    },
    {
        "type": "book",
        "authors": [("Pelikan", "Jaroslav")],
        "title": "The Emergence of the Catholic Tradition (100-600)",
        "publisher": "University of Chicago Press",
        "city": "Chicago",
        "year": 1971,
        "short": "Emergence",
    },
    {
        "type": "article",
        "authors": [("Castellano", "Rosa")],
        "title": "Translation and Authority in Classroom Editions",
        "journal": "Journal of Textual Studies",
        "volume": 9,
        "issue": 3,
        "pages": "210-228",
        "year": 2018,
        "doi": "10.5555/jts.2018.0093",
        "short": "Translation and Authority",
    },
    {
        "type": "book",
        "authors": [("Turabian", "Kate L.")],
        "title": "A Manual for Writers of Research Papers, Theses, and Dissertations",
        "edition": "9th ed.",
        "publisher": "University of Chicago Press",
        "city": "Chicago",
        "year": 2018,
        "short": "Manual for Writers",
    },
    {
        "type": "article",
        "authors": [("Ferreira", "Ana"), ("Lund", "Erik")],
        "title": "Close Reading and the Long Quotation",
        "journal": "College Composition Quarterly",
        "volume": 12,
        "issue": 2,
        "pages": "88-104",
        "year": 2022,
        "doi": "10.5555/ccq.2022.0122",
        "short": "Close Reading",
    },
    {
        "type": "book",
        "authors": [("Jacobs", "Alan")],
        "title": "A Theology of Reading: The Hermeneutics of Love",
        "publisher": "Westview Press",
        "city": "Boulder, CO",
        "year": 2001,
        "short": "Theology of Reading",
    },
]

# Negative controls: student writing that uses the words the rules look for.
ABSTRACT_PROSE = (
    "Abstract as this distinction may sound, everything that follows depends on it. The abstract "
    "nature of the question should not hide how concrete its consequences are for a reader, who is "
    "asked not only to follow an argument but to change the way he lives. It is easy to admire such "
    "reasoning at a distance and much harder to accept what it requires of us."
)
REFERENCES_PROSE = (
    "References to {name} in this paper follow the edition listed at the end, and quotations keep its "
    "spelling and punctuation. References alone do not make an argument, however, and the passages "
    "discussed so far have to be read in the light of the whole work rather than as proof texts."
)
PRAYER_LINES = [
    "Let us pray.",
    "Almighty God, from whom every good gift comes,",
    "teach us to receive what you give with thankful hearts,",
    "to bear what you send with patience,",
    "and to love you above all things.",
    "Through Jesus Christ our Lord.",
    "Amen.",
]
LETTER_OPEN = "Dear Thomas,"
LETTER_CLOSE = ["With affection,", "{first}"]

# Quotations. Block quotes are public-domain prose from another author of the
# public_authors corpus, cut at sentence ends to 100-120 words. Scripture is
# the King James Version.
BLOCK_QUOTES = {
    "augustine": {
        "name": "Augustine",
        "work": "Confessions",
        "text": (
            'Let us look, O Lord, upon the heavens, the work of Thy fingers; clear from our eyes that '
            'cloud, which Thou hast spread under them. There is Thy testimony, which giveth wisdom unto '
            'the little ones: perfect, O my God, Thy praise out of the mouth of babes and sucklings. For '
            'we know no other books, which so destroy pride, which so destroy the enemy and the defender, '
            'who resisteth Thy reconciliation by defending his own sins. I know not, Lord, I know not any '
            'other such pure words, which so persuade me to confess, and make my neck pliant to Thy yoke, '
            'and invite me to serve Thee for nought.'
        ),
    },
    "chesterton": {
        "name": "Chesterton",
        "work": "Orthodoxy",
        "text": (
            'I have given an imaginary triad of such ordinary anti-Christian arguments; if that be too '
            'narrow a basis I will give on the spur of the moment another. These are the kind of thoughts '
            'which in combination create the impression that Christianity is something weak and diseased. '
            'First, for instance, that Jesus was a gentle creature, sheepish and unworldly, a mere '
            'ineffectual appeal to the world; second, that Christianity arose and flourished in the dark '
            'ages of ignorance, and that to these the Church would drag us back; third, that the people '
            'still strongly religious or (if you will) superstitious--such people as the Irish--are weak, '
            'unpractical, and behind the times.'
        ),
    },
    "edwards": {
        "name": "Edwards",
        "work": "Selected Sermons",
        "text": (
            'Your consciences bear me witness, that while I had opportunity, I have not ceased to warn '
            'you and set before you your danger. I have studied to represent the misery and necessity of '
            'your circumstances in the clearest manner possible. I have tried all ways that I could think '
            'of tending to awaken your consciences, and make you sensible of the necessity of your '
            'improving your time, and being speedy in flying from the wrath to come and thorough in the '
            'use of means for your escape and safety. I have diligently endeavored to find out and use '
            'the most powerful motives to persuade you to take care for your own welfare and salvation.'
        ),
    },
    "james": {
        "name": "James",
        "work": "The Varieties of Religious Experience",
        "text": (
            'With this conclusion I turn back and close the circle which I opened in my first lecture, '
            'terminating thus the review which I then announced of inner religious phenomena as we find '
            'them in developed and articulate human individuals. I might easily, if the time allowed, '
            'multiply both my documents and my discriminations, but a broad treatment is, I believe, in '
            'itself better, and the most important characteristics of the subject lie, I think, before us '
            'already. In the next lecture, which is also the last one, we must try to draw the critical '
            'conclusions which so much material may suggest.'
        ),
    },
    "kempis": {
        "name": "Kempis",
        "work": "The Imitation of Christ",
        "text": (
            'Thou oughtest to seek earnestly the grace of devotion, to ask it fervently, to wait for it '
            'patiently and faithfully, to receive it gratefully, to preserve it humbly, to work with it '
            'diligently, and to leave to God the time and manner of heavenly visitation until it come. '
            'Chiefly oughtest thou to humble thyself when thou feelest inwardly little or no devotion, '
            'yet not to be too much cast down, nor to grieve out of measure. God ofttimes giveth in one '
            'short moment what He hath long time denied; He sometimes giveth at the end what at the '
            'beginning of prayer He hath deferred to give.'
        ),
    },
    "mill": {
        "name": "Mill",
        "work": "On Liberty",
        "text": (
            'I have already observed that, owing to the absence of any recognised general principles, '
            'liberty is often granted where it should be withheld, as well as withheld where it should be '
            'granted; and one of the cases in which, in the modern European world, the sentiment of '
            'liberty is the strongest, is a case where, in my view, it is altogether misplaced. A person '
            'should be free to do as he likes in his own concerns; but he ought not to be free to do as '
            'he likes in acting for another, under the pretext that the affairs of another are his own '
            'affairs.'
        ),
    },
    "newman": {
        "name": "Newman",
        "work": "The Idea of a University",
        "text": (
            'Surely we are not driven to theories of this kind, in order to vindicate the value and '
            'dignity of Liberal Knowledge. Surely the real grounds on which its pretensions rest are not '
            'so very subtle or abstruse, so very strange or improbable. Surely it is very intelligible to '
            'say, and that is what I say here, that Liberal Education, viewed in itself, is simply the '
            'cultivation of the intellect, as such, and its object is nothing more or less than '
            'intellectual excellence. Every thing has its own perfection, be it higher or lower in the '
            'scale of things; and the perfection of one is not the perfection of another.'
        ),
    },
    "thoreau": {
        "name": "Thoreau",
        "work": "A Plea for Captain John Brown",
        "text": (
            'I trust that you will pardon me for being here. I do not wish to force my thoughts upon you, '
            'but I feel forced myself. Little as I know of Captain Brown, I would fain do my part to '
            'correct the tone and the statements of the newspapers, and of my countrymen generally, '
            'respecting his character and actions. It costs us nothing to be just. We can at least '
            'express our sympathy with, and admiration of, him and his companions, and that is what I now '
            'propose to do. First, as to his history. I will endeavor to omit, as much as possible, what '
            'you have already read.'
        ),
    },
}

# Three short Scripture quotations (King James Version), each under 40 words.
SCRIPTURE_SHORT = [
    {
        "lead": "As the apostle puts it,",
        "text": (
            "And we know that all things work together for good to them that love God, to them "
            "who are the called according to his purpose."
        ),
        "ref": "(Rom. 8:28)",
    },
    {
        "lead": "The psalmist says of the law,",
        "text": "Thy word is a lamp unto my feet, and a light unto my path.",
        "ref": "(Ps. 119:105)",
    },
    {
        "lead": "The proverb counsels,",
        "text": "Trust in the LORD with all thine heart; and lean not unto thine own understanding.",
        "ref": "(Prov. 3:5)",
    },
]
# One longer passage (King James Version) set as a block quote.
SCRIPTURE_BLOCK = {
    "lead": "The twenty-third psalm says it plainly:",
    "text": (
        "The LORD is my shepherd; I shall not want. He maketh me to lie down in green pastures: he "
        "leadeth me beside the still waters. He restoreth my soul: he leadeth me in the paths of "
        "righteousness for his name's sake. Yea, though I walk through the valley of the shadow of "
        "death, I will fear no evil: for thou art with me; thy rod and thy staff they comfort me."
    ),
    "ref": "(Ps. 23:1-4)",
}
# Four more passages (King James Version), one per past paper in the
# transition scenario (``run.py --transition``): each past paper carries one
# as a plain paragraph, the way a .docx read before quote facts were kept
# stores it. None of them is used in the quotation variants.
TRANSITION_SCRIPTURE = [
    {
        "lead": "The apostle answers the question himself:",
        "text": (
            "Who shall separate us from the love of Christ? shall tribulation, or distress, or "
            "persecution, or famine, or nakedness, or peril, or sword? As it is written, For thy sake "
            "we are killed all the day long; we are accounted as sheep for the slaughter. Nay, in all "
            "these things we are more than conquerors through him that loved us. For I am persuaded, "
            "that neither death, nor life, nor angels, nor principalities, nor powers, nor things "
            "present, nor things to come, Nor height, nor depth, nor any other creature, shall be able "
            "to separate us from the love of God, which is in Christ Jesus our Lord."
        ),
        "ref": "(Rom. 8:35-39)",
    },
    {
        "lead": "The famous chapter describes it in these terms:",
        "text": (
            "Charity suffereth long, and is kind; charity envieth not; charity vaunteth not itself, is "
            "not puffed up, Doth not behave itself unseemly, seeketh not her own, is not easily "
            "provoked, thinketh no evil; Rejoiceth not in iniquity, but rejoiceth in the truth; "
            "Beareth all things, believeth all things, hopeth all things, endureth all things. Charity "
            "never faileth: but whether there be prophecies, they shall fail; whether there be "
            "tongues, they shall cease; whether there be knowledge, it shall vanish away."
        ),
        "ref": "(1 Cor. 13:4-8)",
    },
    {
        "lead": "The prophet puts the promise this way:",
        "text": (
            "Hast thou not known? hast thou not heard, that the everlasting God, the LORD, the Creator "
            "of the ends of the earth, fainteth not, neither is weary? there is no searching of his "
            "understanding. He giveth power to the faint; and to them that have no might he "
            "increaseth strength. Even the youths shall faint and be weary, and the young men shall "
            "utterly fall: But they that wait upon the LORD shall renew their strength; they shall "
            "mount up with wings as eagles; they shall run, and not be weary; and they shall walk, "
            "and not faint."
        ),
        "ref": "(Isa. 40:28-31)",
    },
    {
        "lead": "The sermon opens with these words:",
        "text": (
            "Blessed are the poor in spirit: for theirs is the kingdom of heaven. Blessed are they "
            "that mourn: for they shall be comforted. Blessed are the meek: for they shall inherit the "
            "earth. Blessed are they which do hunger and thirst after righteousness: for they shall be "
            "filled. Blessed are the merciful: for they shall obtain mercy. Blessed are the pure in "
            "heart: for they shall see God. Blessed are the peacemakers: for they shall be called the "
            "children of God. Blessed are they which are persecuted for righteousness' sake: for "
            "theirs is the kingdom of heaven."
        ),
        "ref": "(Matt. 5:3-10)",
    },
]
# Turabian notes that carry a citation plus one sentence of the writer's own,
# added after the note's citation.
DISCURSIVE_NOTES = [
    "The point is easy to miss, and later readers have often passed over it.",
    "I take the plain reading here, though the wording allows another.",
    "This is not the only place where the author turns an objection into an argument.",
    "The same claim returns later in a sharper form, as the next section shows.",
    "Readers who find this too strong should compare the more cautious wording of the opening.",
    "I have kept the author's emphasis, since the argument depends on it.",
]
# Student writing that is indented by hand but is not a quotation.
OWN_INDENTED = {
    "prayer": PRAYER_LINES,
    "poem": [
        "The morning comes with little noise,",
        "a kettle, and a window's light,",
        "and what I meant to carry through",
        "is set beside me for the day.",
        "I did not choose the hour I woke,",
        "but I may choose the way I go.",
    ],
    "outline": [
        "1. The problem of attention",
        "2. Two older answers to it",
        "3. What the objection overlooks",
        "4. A practical conclusion",
    ],
    "letter": [LETTER_OPEN, *LETTER_CLOSE],
}

/* habit-guide.js: a short made-up example for every habit a teacher can see,
   so no habit is ever a name and a number alone.

   Where a page has the student's own words to show (a counted sentence, or a
   passage from original/habit_examples.py) those come first and these are not
   used. They fill the gaps: a habit this paper does not use, a habit the
   comparison leaves out, one that needs a typing record, and the page before any
   paper is analysed. The pages always label them "Made-up example", so they
   are never taken for a student's writing.

   Each habit has what a high reading looks like and, where a contrast helps,
   what a low one looks like. [[double brackets]] mark the part that counts.
   tests/test_habit_guide.py runs the real counters over these sentences, so a
   mark here is something Original really counts.

   Loaded before evidence-cards.js as window.HabitGuide; node's unit tests
   load the same file through require(). */
(function (root) {
  'use strict';

  // code: [higher, lower, label for the first, label for the second].
  // The labels are "Higher" and "Lower" unless given.
  var SAMPLES = {
    // Words and sentences
    type_token_ratio: ['The old dog slept while two kittens chased a leaf.', 'The dog saw [[the]] cat and [[the]] [[cat]] [[saw]] [[the]] [[dog]].'],
    hapax_legomena_rate: ['[[Rain]] [[tapped]] [[on]] [[our]] [[tin]] [[roof]] [[all]] [[night]].', 'The rain fell, the rain fell.'],
    mean_sentence_length: ['When the bell rang, all of us ran to the field to see who had won the race.', 'The bell rang. We ran.'],
    sentence_length_variance: ['Stop. The river had come up over the road in the night, and nobody could get to school.', 'The river was high. The road was wet. The school was shut.'],
    function_word_ratio: ['[[He]] [[was]] [[at]] [[the]] end [[of]] [[the]] line.', 'Bright red kites filled windy skies.'],
    passive_voice_ratio: ['The window [[was broken]] by the storm.', 'The storm broke the window.'],
    modal_verb_ratio: ['We [[should]] ask first, and they [[might]] say yes.', 'We asked first, and they said yes.'],
    stop_word_ratio: ['[[It]] [[is]] [[not]] [[at]] [[the]] back [[of]] [[the]] room.', 'Farmers plant corn.'],
    avg_word_length: ['[[Scientists]] [[discovered]] [[several]] [[underwater]] [[volcanoes]].', 'We saw a big red dog run by.'],
    // Connecting ideas
    discourse_marker_density: ['It rained. [[However]], we played. [[Then]] we went home, [[because]] it was late.', 'It rained. We played. We went home.'],
    additive_ratio: ['The book is short. [[Also]], it is funny. [[Moreover]], it is true.', 'The book is short. However, it is dull.'],
    adversative_ratio: ['The team lost. [[However]], they played well.', 'The team won. Also, they played well.'],
    causal_ratio: ['We stayed inside [[because]] it was raining.', 'We stayed inside. However, we had fun.'],
    temporal_ratio: ['[[First]], mix the flour. [[Then]] add the eggs.', 'Mix the flour. However, do not add the eggs.'],
    thematic_progression_score: ['We found a [[map]]. The [[map]] showed an old mine.', 'We found a map. My brother was hungry.'],
    pronoun_reference_density: ['Sam lost [[his]] kite, so [[he]] looked for [[it]] all day.', 'Sam lost a kite, so Sam looked all day.'],
    lexical_chain_density: ['The [[garden]] needs [[water]]. We [[water]] the [[garden]] at night.', 'The garden needs water. My aunt drives a truck.'],
    paragraph_topic_position: ['[[Honey bees help farmers grow food.]] They go from one to the next. We would have less to eat if they were gone.', 'There is one thing to know. Honey bees help farmers grow food.'],
    avg_paragraph_length: ['The lake froze. We walked on it. Dad drilled a hole. We caught two fish.', 'The lake froze. We walked on it.', 'A longer paragraph', 'A shorter paragraph'],
    sentence_opener_variety: ['[[Snow]] fell. [[We]] ran out. [[Nobody]] was cold.', '[[We]] saw snow. [[We]] ran out. [[We]] were not cold.'],
    cohesion_device_ratio: ['The coach was late. [[He]] missed the game. [[However]], we won [[it]].', 'Rain fell. Buses stopped. Schools closed.'],
    transition_density: ['Pets need care. [[For example]], a dog needs walks. [[In fact]], it needs two a day.', 'Pets need care. A dog needs two walks a day.'],
    // Voice and claims
    epistemic_certainty_ratio: ['This is [[clearly]] the best plan.', 'This is [[perhaps]] the best plan.'],
    hedging_density: ['[[Perhaps]] the bus is late. It [[may]] be the snow.', 'The bus is late. It is the snow.'],
    assertion_density: ['The rule is [[clearly]] unfair.', 'The rule is unfair.'],
    source_integration_style: ['[[According to Dr. Lee, most teens sleep too little (Lee 12).]]', 'Most teens sleep too little.'],
    counter_argument_ratio: ['[[However]], some students like the early bell.', 'Some students like the early bell.'],
    claim_density: ['[[This shows]] that the plan works. [[Therefore]], we should keep it.', 'The plan works. We should keep it.'],
    question_ratio: ['[[Why do we start so early?]]', 'We start too early.'],
    imperative_density: ['[[Consider]] the cost.', 'The cost is high.'],
    first_person_ratio: ['[[I]] think [[we]] should plant trees in [[our]] park.', 'They think she should plant trees in their park.'],
    appeal_to_authority_density: ['[[According to]] Dr. Lee, sleep helps memory.', 'Sleep helps memory.'],
    conclusion_strategy_score: ['In conclusion, we should save the park.', 'So, will you help us save the park?', 'Sums up', 'Asks the reader'],
    theological_register_score: ['The [[church]] teaches that [[grace]] is a gift from [[God]].', 'The school teaches that music is a gift.'],
    // Punctuation and letters
    char_trigram_entropy: ['Quick foxes jump over my lazy brown dogs.', 'R[[ing]] the bell, br[[ing]] the cake and s[[ing]].'],
    punctuation_diversity: ['Wait[[!]] Is it Tom[[,]] Ann[[,]] or you[[?]] Tell me[[:]] I must know[[.]]', 'It was Tom[[.]] He was late[[.]]'],
    comma_rate: ['After lunch[[,]] tired and full[[,]] we slept.', 'We slept after lunch.'],
    semicolon_colon_rate: ['Bring three things[[:]] a hat, a coat and a map.', 'Bring a hat, a coat and a map.'],
    parenthetical_rate: ['My cousin [[(the tall one)]] won the race.', 'My tall cousin won the race.'],
    dash_rate: ['We had one chance [[-]] and we took it.', 'We had one chance and we took it.'],
    quote_rate: ['"Hurry up," she said.', 'She told us to hurry up.'],
    // Grammar
    pos_bigram_entropy: ['Slowly, the tired old man climbed up. Who was he?', '[[The dog]] saw [[the cat]]. [[The cat]] saw [[the bird]].'],
    pos_trigram_entropy: ['Slowly, the tired old man climbed up. Who was he?', 'We sat [[on the bus]]. We ate [[in the park]]. We hid [[under the bridge]].'],
    noun_verb_ratio: ['The [[size]] of the [[crowd]] at the [[game]] was a [[surprise]].', 'We [[ran]], [[jumped]], [[laughed]] and [[sang]].', 'More nouns', 'More verbs'],
    adjective_rate: ['A [[small]], [[wet]] dog sat by the [[old]] gate.', 'A dog sat by the gate.'],
    adverb_rate: ['She [[quickly]] and [[quietly]] shut the door.', 'She shut the door.'],
    subordination_ratio: ['We left [[because it rained]] and ran [[until we saw]] the house.', 'It rained. We left and ran to the house.'],
    clause_depth_mean: ['She said [[that he knew]] [[who won]].', 'She spoke. The boy won.'],
    contraction_rate: ['We [[can\u2019t]] go, and they [[don\u2019t]] mind.', 'We cannot go, and they do not mind.'],
    sentence_initial_conjunction_rate: ['[[But]] nobody came.', 'Nobody came.'],
    that_which_ratio: ['The bike [[that]] I ride is red.', 'The bike [[which]] I ride is red.', 'Uses that', 'Uses which'],
    citation_style_consistency: ['Sleep helps memory [[(Lee 12)]]. It also helps mood [[(Shaw 40)]].', 'Sleep helps memory [[(Lee 12)]]. It also helps mood [[(Shaw, 2019)]].', 'One format', 'Mixed formats'],
    list_marker_preference: ['[[1.]] Wash the pan.\n[[2.]] Dry the pan.', '[[-]] Wash the pan.\n[[-]] Dry the pan.', 'Numbers', 'Bullets'],
    abbreviation_tendency: ['The [[NT]] was written in Greek.', 'The [[New Testament]] was written in Greek.'],
    // Unevenness and rhythm
    burstiness: ['Run! The whole hill was sliding down toward the little houses by the lake.', 'The hill was high. The lake was deep. The house was small.'],
    perplexity_proxy: ['The [[astronomer]] saw a [[crimson]] [[nebula]].', 'The man saw a red light in the sky.'],
    repetition_gap_entropy: ['The [[storm]] was a bad [[storm]], a [[storm]] we feared. Later we ate, slept, and drove home.', 'A [[storm]] came at noon. Hail from the [[storm]] broke glass. By night the [[storm]] was gone.', 'Close together', 'Spread out'],
    transition_predictability: ['Our [[river]] is dirty.\n\nTo clean the [[river]], we need help.', 'Our river is dirty.\n\nMy sister plays chess.'],
    vocabulary_introduction_rate: ['Foxes hunt mice at night. Foxes hunt at night and foxes hunt mice.', 'Foxes hunt. Foxes hunt mice. Foxes hunt mice at night.', 'New words come early', 'New words come late'],
    filler_hedge_cluster_rate: ['It [[might]] [[possibly]] be true.', 'It might be true.'],
    stress_entropy_unigram: ['The [[cat]] was on the [[mat]].', '[[Big]] [[dogs]] [[dig]] [[deep]] [[holes]].', 'Strong and weak beats mixed', 'Nearly all strong'],
    stress_entropy_bigram: ['[[Dogs]] [[bark]] when the [[mail]] [[comes]] to the [[door]].', 'The [[cat]] will [[run]] to [[catch]] the [[ball]].', 'Beats keep changing', 'Steady beat'],
    clausulae_consistency: ['At last we all went [[home]].', 'At last we saw the [[garden]].', 'Ends on a strong beat', 'Ends on a weak beat'],
    breath_group_variance: ['Go. We have to be at the station before the last train leaves.', 'The sun is hot. The sand is hot. The sea is cold.'],
    // Argument
    structural_centrist_penalty: ['[[I think]] the park should stay. [[For example]], children play there.', 'The park is near the school. Children play there.'],
    argument_sequence_likelihood: ['Past paper: a question, then two reasons.\nThis paper: a question, then two reasons.', 'Past paper: a question, then two reasons.\nThis paper: no question and no reasons.', 'Alike', 'Not alike'],
    semantic_field_dispersion: ['The moon is cold. My uncle bakes bread. Trains run late.', 'The moon is cold. The moon has no air. The moon is dusty.'],
    semantic_centroid_proximity: ['Past paper: our soccer team won.\nThis paper: our soccer team lost.', 'Past paper: our soccer team won.\nThis paper: volcanoes form islands.', 'Close', 'Far'],
    // Mistakes
    error_kl_divergence: ['Past papers: mostly doubled words (the the).\nThis paper: mostly comma splices.', 'Past papers: mostly comma splices.\nThis paper: mostly comma splices.', 'Different mistakes', 'Same mistakes'],
    stumble_rate_consistency: ['Past papers: two slips a page.\nThis paper: two slips a page.', 'Past papers: two slips a page.\nThis paper: no slips.', 'Same rate', 'Different rate'],
    punctuation_error_ratio: ['We won the game[[!!]] It was late[[,,]] so we left.', 'We won the game! It was late, so we left.'],
    // Shape and deeper rhythm
    catastrophe_index: ['The town voted to close the pool. [[But where will the children swim?]]', 'The town voted to close the pool. It will close in May.', 'Ends open', 'Ends closed'],
    clausula_type_consistency: ['We walked to the [[park]]. Then we sat in the [[shade]].', 'We walked to the [[library]]. Nobody was in [[it]].', 'Alike', 'Different'],
    breath_group_regularity: ['We came home[[,]] we ate lunch[[,]] we fell asleep[[.]]', 'Sadly[[,]] nobody in the whole town had seen the dog[[.]]'],
    vowel_sonority_ratio: ['[[We]] [[see]] the [[snow]] on the [[road]].', 'The cat sat on a rug.'],
    arc_resolution_score: ['The night before the race I lay awake and listened to the rain on the roof. We ran. We won.', 'We ran. We won. The night after the race I lay awake and listened to the rain on the roof.', 'Shorter at the end', 'Longer at the end'],
    metric_flatness_score: ['Two paragraphs with the same beat, line after line.', 'One quick, choppy paragraph, then a slow one.'],
    clausula_shape_preference: ['We [[ate cold fresh bread]].', 'It was a kind [[of comedy]].', 'Heavy ending', 'Light ending'],
    error_topology_consistency: ['Comma splices always in the last sentence of a paragraph.', 'Comma splices anywhere in a paragraph.', 'Same place', 'Any place'],
    article_omission_rate: ['We went to [[store]] and bought apple.', 'We went to the store and bought an apple.'],
    pronoun_ambiguity_rate: ['The cup hit the plate, and [[it]] broke.', 'The cup fell, and [[it]] broke.'],
    comma_splice_rate: ['[[The bus was late, we walked home.]]', 'The bus was late, so we walked home.'],
    // Word choice
    semantic_field_concentration: ['The [[river]] rose. The [[river]] took the bridge. We fear the [[river]].', 'The river rose. Trees fell. The bridge broke.'],
    polysyndeton_ratio: ['We saw [[lions and tigers and bears]].', 'We saw [[lions, tigers, bears]].', 'Repeats and', 'Only commas'],
    chiasmus_rate: ['We [[eat]] to [[live]]; we do not [[live]] to [[eat]].', 'We eat so that we can live.'],
    latinate_ratio: ['The [[decision]] of the [[government]] was a [[creative]] one.', 'The town made a good choice.'],
    nominalization_density: ['Their [[kindness]] led to an [[improvement]].', 'They were kind, and things got better.'],
    // Sources
    signal_verb_entropy: ['Lee [[argues]] that sleep helps. Shaw [[notes]] that it helps mood.', 'Lee [[says]] that sleep helps. Shaw [[says]] that it helps mood.'],
    signal_verb_assertiveness: ['Lee [[shows]] that sleep helps.', 'Lee [[suggests]] that sleep helps.', 'Sounds sure', 'Sounds unsure'],
    source_loyalty_index: ['Sleep helps memory [[(Lee 12)]]. It also helps mood [[(Lee 30)]].', 'Sleep helps memory [[(Lee 12)]]. It also helps mood [[(Shaw 40)]].', 'Same source again', 'A new source each time'],
    block_quote_rate: ['Lee puts it this way:\n    [[A child who sleeps well remembers more, argues less and learns faster than a child who does not.]]', 'Lee says that sleep "helps children learn."', 'Set apart', 'Inside the sentence'],
    citation_density_cv: ['Three citations in one paragraph and none in the next.', 'One citation in every paragraph.', 'Bunched', 'Spread out'],
    ibid_usage_rate: ['1. Lee, Sleep and School, 12.\n2. [[Ibid.]], 30.', '1. Lee, Sleep and School, 12.\n2. Lee, Sleep and School, 30.'],
    citation_position_pref: ['[[Lee]] says that sleep helps memory (12).', 'Sleep helps memory [[(Lee 12)]].', 'Named in the sentence', 'Only in the bracket'],
    paraphrase_density: ['Lee found that rested students remember more (12).', 'Lee found that rested students "[[remember nearly everything they hear]]" (12).', 'In the writer\u2019s own words', 'Quoted'],
    // Letters and small words beside the past papers
    char_trigram_profile_divergence: ['Past papers: many words with -ing.\nThis paper: hardly any.', 'Past papers: many words with -ing.\nThis paper: just as many.', 'Different', 'Alike'],
    function_word_profile_divergence: ['Past papers: "of the" again and again.\nThis paper: hardly any.', 'Past papers: "of the" again and again.\nThis paper: just as often.', 'Different', 'Alike'],
    // Typing (switched off) and evenness (switched off)
    typing_speed_cv: ['Fast, then slow, then fast again.', 'The same speed from start to end.'],
    burst_ratio: ['Whole sentences typed in one quick go.', 'A few letters at a time.'],
    deletion_rate: ['Types a word, deletes it, types another.', 'Types straight through.'],
    pause_density: ['Stops to think before most sentences.', 'Hardly stops.'],
    paste_event_rate: ['A paragraph appears all at once.', 'Every word is typed.'],
    revision_depth: ['Goes back and rewrites the first paragraph.', 'Fixes only the last word typed.'],
    sentence_length_dispersion_ratio: ['Long and short sentences mixed all the way through.', 'Every sentence about the same length.'],
    window_feature_variance_ratio: ['A chatty start and a formal end.', 'The same way of writing from start to end.'],
    function_word_burstiness_ratio: ['Many uses of "the" in one paragraph and few in the next.', '"The" about as often in every paragraph.'],
    punctuation_dispersion_ratio: ['Many commas in one paragraph and none in the next.', 'About as many commas in every paragraph.'],
    vocab_introduction_flatness: ['New words arrive at the same pace all the way through.', 'Many new words at first, then few.'],
    clause_depth_variance_ratio: ['Plain sentences beside tangled ones.', 'Every sentence built the same way.'],
  };

  // What each habit is, for the ones a comparison leaves out: there the
  // server's own words only say why it is left out.
  var ABOUT = {
    sentence_length_variance: 'How far sentence lengths spread around the average.',
    conclusion_strategy_score: 'How the last paragraph closes: summing up, asking the reader to act, or something else.',
    list_marker_preference: 'Whether lists use numbers, letters or bullets.',
    filler_hedge_cluster_rate: 'Whether softening words such as might and possibly come close together.',
    breath_group_variance: 'How much the number of syllables changes from sentence to sentence.',
    semantic_field_dispersion: 'Whether each sentence uses different words or keeps to the same few.',
    metric_flatness_score: 'Whether every paragraph has about the same rhythm.',
    error_topology_consistency: 'Whether comma splices fall in the same part of each paragraph.',
    article_omission_rate: 'Places where a, an or the seems to be missing.',
    chiasmus_rate: 'Two words turned around in the second half of a sentence.',
    citation_density_cv: 'Whether citations come in bunches or are spread through the paper.',
    typing_speed_cv: 'How much typing speed changes while writing.',
    burst_ratio: 'How much of the booklet was typed in quick runs.',
    deletion_rate: 'How often the writer deletes while typing.',
    pause_density: 'How often the writer stops typing.',
    paste_event_rate: 'How often text is pasted in.',
    revision_depth: 'How far back the writer goes to change things.',
    sentence_length_dispersion_ratio: 'Whether long and short sentences are mixed evenly through the paper.',
    window_feature_variance_ratio: 'How much the writing changes from one part of the paper to the next.',
    function_word_burstiness_ratio: 'Whether small words such as the and of come evenly or in bunches.',
    punctuation_dispersion_ratio: 'Whether punctuation is spread evenly through the paper.',
    vocab_introduction_flatness: 'Whether new words arrive at a steady pace.',
    clause_depth_variance_ratio: 'Whether plain and tangled sentences are mixed.',
  };
  function aboutOf(code) {
    return Object.prototype.hasOwnProperty.call(ABOUT, code) ? ABOUT[code] : '';
  }

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  var marked = function (s) {
    return esc(s).replace(/\[\[/g, '<mark>').replace(/\]\]/g, '</mark>');
  };
  function sampleOf(code) {
    var s = Object.prototype.hasOwnProperty.call(SAMPLES, code) ? SAMPLES[code] : null;
    if (!s) return null;
    return { higher: s[0], lower: s[1] || '', higherLabel: s[2] || 'Higher', lowerLabel: s[3] || 'Lower' };
  }
  // The made-up example as one block, or '' for a code that has none.
  // `lead`: why it is here ("This paper has none."), shown above it.
  function sampleHTML(code, lead) {
    var s = sampleOf(code);
    if (!s) return '';
    var side = function (label, text) {
      return text ? '<div class="hx-s"><span class="hx-s-l">' + esc(label) + '</span><span class="hx-s-t">' + marked(text) + '</span></div>' : '';
    };
    return '<div class="hx hx-made" data-made="' + esc(code) + '"><p class="hx-h">Made-up example' + (lead ? ' <span>' + esc(lead) + '</span>' : '') + '</p>' +
      '<div class="hx-pair">' + side(s.higherLabel, s.higher) + side(s.lowerLabel, s.lower) + '</div></div>';
  }

  var API = { SAMPLES: SAMPLES, ABOUT: ABOUT, aboutOf: aboutOf, sampleOf: sampleOf, sampleHTML: sampleHTML };
  if (typeof module !== 'undefined' && module.exports) module.exports = API;
  else root.HabitGuide = API;
})(this);

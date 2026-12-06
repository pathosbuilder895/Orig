/* writing-state-data.js: the fictional papers behind the Writing State demo
   page and its conversation packet. James Whitfield's
   take-home paper and his three teacher-approved past papers, written out in
   full so every example can be shown inside its whole paragraph and opened in
   the paper. Everything here is invented.

   The plain numbers on the habit lists (dashes per 100 words and so on) are
   counted from these texts by count() below, so the page, the packet and the
   text cannot disagree; tests/test_teacher_demo_site.py checks the direction
   of each listed habit against js/feature-data.js. */
(function () {
  const PAPER = {
    id: 'paper', title: 'The Hypostatic Union', when: 'take-home · 24 Mar 2026', kind: 'this',
    paras: [
      'The doctrine of the hypostatic union stands at the centre of classical Christology. It describes the real union of the divine and human natures in the one person of Christ. The Council of Chalcedon gave this teaching its most enduring and influential formulation, in 451. Its definition, in turn, has shaped the theological reflection of the church for many centuries.',
      'The hypostatic union represents a profound theological synthesis of the divine and the human. It resolves the tension between the two natures within a single person. It preserves the full integrity of both natures without any confusion or change. This careful balance is perhaps the most significant achievement of the Chalcedonian settlement.',
      'The background to the council is complex, and it deserves careful attention from the reader. The Alexandrian and Antiochene schools approached the question from different starting points. Alexandria, for its part, emphasised the unity of the person of the incarnate Word of God. Antioch, by contrast, emphasised the full, distinct humanity of Christ in his earthly life.',
      'Furthermore, the Antiochene school maintained a careful distinction between the two natures. This distinction carefully preserved the fullness of the humanity of Christ in its theology. It may have also reflected, in part, a wider interest in the moral life of Christ. Its many critics seemed to suspect that it divided Christ into two separate persons.',
      'Moreover, it seems plausible that Cyril may have intended something like a communication of attributes. His language could perhaps be read as an early form of the later doctrine. Some modern scholars suggest that his emphasis on unity was largely pastoral in nature. It appears likely that his deepest concern was the reality of salvation itself.',
      'Additionally, the controversy with Nestorius brought these differences into sharp and public focus. The title Theotokos soon became the most visible point of disagreement between the parties. Nestorius appeared to prefer the title Christotokos as a safeguard for the human nature. Cyril regarded this preference as a serious denial of the true unity of Christ.',
      'In addition, the Formula of Reunion in 433 offered a possible path toward agreement. It clearly affirmed the unity of the person while also acknowledging the two natures. This compromise, for a time, may have reduced the tension between the two schools. It did not, however, fully or finally settle the underlying theological questions of the debate.',
      'Consequently, the Council of Chalcedon was convened to address the continuing dispute in 451. The council, in turn, received the Tome of Leo as a faithful statement of orthodox teaching. Leo described each nature as acting in full communion with the other in Christ. This language would seem to balance the concerns of both theological traditions.',
      'Furthermore, the definition itself is marked by a remarkable degree of careful balance. It is, in the final analysis, a doctrine of careful equilibrium maintained across many centuries. The four adverbs of the definition set clear and firm limits on what may be said. Each adverb perhaps guards against a particular error in the earlier Christology.',
      'Moreover, the definition does not attempt to explain how the union takes place. It appears to describe the boundaries of the mystery rather than its inner workings. This deliberate restraint may be one of the main reasons for its lasting authority in the church. It leaves room, however, for continued reflection within the limits that it carefully sets.',
      'Additionally, the reception of Chalcedon was not uniform across the whole of the church. Several communities, in Egypt and Syria, rejected the definition as a concession to Nestorius. These painful divisions have continued in various forms to the present day. Recent ecumenical dialogue has perhaps narrowed the distance between these traditions considerably.',
      'In addition, the communication of attributes follows logically from the union of the natures. Consequently, what is said of one nature may be said of the one person. This principle, in turn, allows the church to say that God was truly born, and suffered. It also seems to protect the unity of Christ that the definition was written to defend.',
      'Furthermore, one might suggest that the definition appears to leave room for later development. It would seem that later councils tend to confirm this reading of the text. The Third Council of Constantinople in 681 may be understood as an extension of the settlement. Its teaching on the two wills of Christ clearly follows the same pattern of balance.',
      'In conclusion, the doctrine of the hypostatic union stands as a lasting theological synthesis. It holds together the divine and human natures without any confusion or division. Its careful language, in turn, has perhaps guided Christian reflection for more than fifteen centuries. It remains, even today, an essential foundation for orthodox Christology in the church.'
    ]
  };

  const PAST = [
    { id: 'p1', title: 'In-Class Essay: Christology', when: 'written in class · 15 Jan 2026', kind: 'past',
      paras: [
        'The question is not whether Christ was divine, but how the New Testament can say so without ever arguing for it. Paul writes hymns about it, John writes a prologue about it, and Hebrews opens by assuming it in a sentence of Greek that no one in the room would have called controversial. Nobody defends the claim. Everyone sings it.',
        'But the councils had to argue, because by the fourth century the singing had stopped being enough. What Nicaea produced was not a new doctrine \u2014 it was an old one under pressure, forced into prose.',
        'Chalcedon didn’t solve the problem. What it did \u2014 and this matters \u2014 was fence it: two natures, one person, and four adverbs telling us what we must not say about how they meet. Nestorius’s real mistake wasn’t the two-sons charge \u2014 it was letting the debate happen in Greek metaphysics instead of the nursery at Bethlehem. Cyril meant what he said. Why else would he fight so hard?',
        'Nobody at Chalcedon thought they had explained the incarnation. They thought they had stopped two bad explanations from winning, and that, for bishops arguing in a hot church in October, is no small thing.',
        'The creed is a fence, not a photograph. It tells us where the road ends, and leaves the walking to us.'
      ] },
    { id: 'p2', title: 'Midterm Exam: Romans 8–11', when: 'proctored exam · 14 Feb 2026', kind: 'past',
      paras: [
        'Paul does not change the subject at chapter nine. He has just said that nothing can separate us from the love of God, and the very next thing he does is grieve over the people to whom the promises were given \u2014 which would be a strange way to celebrate an unbreakable love unless the two thoughts were the same thought. They are.',
        'But the objection he raises against himself is sharper than the one his readers would have raised. If the promise can fail for Israel, it can fail for anyone. So has God’s word failed? Paul’s answer is no, and I think he means it as an answer, not a shrug.',
        'Chapter ten is where most readers get lost. They read it as a lecture on faith. It isn’t. It’s Paul quoting Moses back to himself, showing that the word was always near \u2014 in the mouth, in the heart \u2014 and that stumbling was never the end of the story.',
        'Then chapter eleven turns the argument around. Has God rejected his people? By no means. Paul is one of them, and so is the remnant he names, and the hardening he describes is partial and for a time \u2014 not a verdict but a delay with a purpose.',
        'The olive tree answers it \u2014 not by softening the warning, but by putting the reader inside it. Grafted branches have no grounds for confidence except the root. And the root is holy.'
      ] },
    { id: 'p3', title: 'Response Paper: Hermeneutics', when: 'instructor verified · 16 Mar 2026', kind: 'past',
      paras: [
        'Every reader arrives with a prior reading. Gadamer’s point is not that our assumptions are a regrettable fog we should try to wipe off the glass before we begin, but that without them we could not see the text as a text at all. The fog is the eye.',
        'When he calls understanding a “fusion of horizons”, he is describing a meeting, not a surrender; the word is fusion, not replacement.',
        'The obvious worry is that this licenses any reading at all. It does not. A horizon can be widened by the text and found wrong by it, which is precisely what a bad reading cannot survive.',
        'I learned this with Jonah. I read it for years as a fish story with a moral attached. Then I read it again after a summer with refugees, and the last verse \u2014 the question God asks and Jonah never answers \u2014 would not leave me alone. Was the book about the fish at all?',
        'Gadamer would say that I had not been wrong the first time, only small. The text was large enough to correct me, and patient enough to wait. That is the argument in one summer.',
        'So the discipline is not to arrive empty, but to arrive correctable.'
      ] }
  ];

  // ── Counting, so every plain number comes from the text above ──
  const words = s => (s.match(/[A-Za-z0-9’']+/g) || []).length;
  const sentences = s => s.match(/[^.!?]+[.!?]+[”"]?/g) || [];
  const HEDGE = /\b(perhaps|may|might|could|seems?|seemed|appears?|appeared|likely|possibly|suggests?|something like|would seem|tend to|plausible)\b/gi;
  const LINK = /^(Furthermore|Moreover|Additionally|In addition|Consequently|In conclusion),/;
  function count(doc) {
    const text = doc.paras.join('\n\n');
    const sents = doc.paras.flatMap(sentences).map(x => x.trim());
    const lens = sents.map(words);
    const mean = lens.reduce((a, b) => a + b, 0) / lens.length;
    const sd = Math.sqrt(lens.reduce((a, b) => a + (b - mean) * (b - mean), 0) / lens.length);
    const n = words(text);
    const per100 = k => k / n * 100;
    return {
      words: n, sentences: sents.length, paragraphs: doc.paras.length,
      sentenceLengths: lens, meanSentence: mean, sentenceSwing: sd,
      dashes: (text.match(/\u2014/g) || []).length,
      dashRate: per100((text.match(/\u2014/g) || []).length),
      hedges: (text.match(HEDGE) || []).length,
      hedgeRate: per100((text.match(HEDGE) || []).length),
      linkOpeners: doc.paras.filter(p => LINK.test(p)).length + sents.filter(s => LINK.test(s)).length - doc.paras.filter(p => LINK.test(p)).length,
      linkParas: doc.paras.filter(p => LINK.test(p)).length,
      questions: sents.filter(s => /\?[”"]?$/.test(s)).length,
      commaRate: per100((text.match(/,/g) || []).length),
      paraLength: n / doc.paras.length
    };
  }

  const root = typeof window !== 'undefined' ? window : globalThis;
  root.WritingStateData = { PAPER, PAST, count, HEDGE, LINK, words, sentences };
})();

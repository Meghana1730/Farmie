/**
 * Every word the farmer reads, in one file.
 *
 * Farmie speaks Hindi, so the screen speaks Hindi too — an interface in English
 * wrapped around a Hindi voice would be a strange thing to hand someone. Keeping
 * the copy here rather than scattered through components means the whole
 * interface can be checked, or translated to another Indian language, in one
 * place.
 */

export const UI = {
  /** Ready — nothing has started yet. */
  ready: {
    tagline: 'खेती की सलाह, अपनी भाषा में — बस बोलकर पूछिए',
    micNote: 'माइक्रोफ़ोन की अनुमति देनी होगी',
    examples: [
      'गेहूं में पीले धब्बे आ रहे हैं',
      'दो एकड़ में कितनी खाद डालूं',
      'आज छिड़काव करूं या नहीं',
      'प्याज का मंडी भाव क्या है',
      'पीएम किसान की किस्त नहीं आई',
    ],
  },

  /** Connecting — tell them to wait, and roughly how long. */
  connecting: {
    title: 'जुड़ रहे हैं',
    body: 'फार्मी को बुला रहे हैं, थोड़ा रुकिए',
    hint: 'कुछ ही पल लगेंगे',
  },

  /** The live status line: who is talking right now. */
  status: {
    connecting: 'जुड़ रहे हैं',
    warmingUp: 'तैयार हो रही हैं',
    listening: 'सुन रही हूं, बोलिए',
    thinking: 'सोच रही हूं',
    speaking: 'फार्मी बोल रही हैं',
    micOff: 'माइक बंद है',
    reconnecting: 'दोबारा जुड़ रहे हैं',
  },

  /** Call ended — always offer the way back in. */
  ended: {
    title: 'बातचीत खत्म हुई',
    body: 'जब भी ज़रूरत हो, फिर पूछ लीजिएगा',
    again: 'फिर से बात करें',
  },

  /** Microphone blocked — say what happened, then how to undo it. */
  micDenied: {
    title: 'माइक्रोफ़ोन की अनुमति नहीं मिली',
    body: 'फार्मी से बात करने के लिए माइक्रोफ़ोन चाहिए. अभी ब्राउज़र ने अनुमति रोक रखी है.',
    howToTitle: 'ऐसे चालू करें',
    steps: [
      'पते वाली पट्टी में बाईं ओर ताले के निशान पर दबाइए',
      'माइक्रोफ़ोन को अनुमति दीजिए',
      'फिर नीचे दिया बटन दबाइए',
    ],
    retry: 'दोबारा कोशिश करें',
  },

  /** Something else broke. */
  error: {
    title: 'अभी बात नहीं हो पा रही',
    body: 'नेटवर्क या सर्वर में दिक्कत लग रही है. थोड़ी देर बाद फिर कोशिश कीजिए.',
    retry: 'फिर से कोशिश करें',
  },

  /** Shown while the transcript is still empty. */
  transcript: {
    empty: 'आपकी बात यहां लिखी दिखेगी',
    you: 'आप',
    agent: 'फार्मी',
  },

  /** The standing disclaimer. Farmie advises; it does not decide. */
  disclaimer:
    'फार्मी सिर्फ सलाह देती है. दवा और योजना की पक्की जानकारी के लिए अपने कृषि विज्ञान केंद्र या किसान कॉल सेंटर 1800-180-1551 से बात करें.',
} as const;

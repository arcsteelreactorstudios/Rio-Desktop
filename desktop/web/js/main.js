"use strict";
/* Starts the app once every part is loaded. */

// ------------------------------------------------------------------ start
(async () => {
  if (!TOKEN) return location.protocol === "https:" ? signIn() : (document.body.innerHTML = "<p style='padding:40px'>Open RioFlow from its desktop shortcut.</p>");
  while (await refreshState(), !S.state) await new Promise(k => setTimeout(k, 1500));      // a phone can lose the PC right here
  goHome();
  if (START_CHAT && S.state.chats.some(c => c.id === START_CHAT)) (async () => {
    for (let i = 0; i < 4 && !S.chat; i++) await openChat(START_CHAT).catch(() => { });
  })();
  webMessages();
  if (S.mode === "code" && innerWidth >= 1100) openPane("env");
  if (S.state.settings.introduction === "done") return afterMeeting();
  await askMine();
  if (!S.state.default_model.model) await chooseModel();
  await meet();                                               // the questions, while the model downloads
})();

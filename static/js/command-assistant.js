(() => {
  "use strict";

  const root = document.getElementById("cdvms-assistant");
  if (!root) return;

  const defaultVoiceEndedMessage = gettext("Voice chat ended; your microphone is off.");
  const panel = root.querySelector(".assistant-panel");
  const launcher = root.querySelector(".assistant-launcher");
  const messagesElement = root.querySelector(".assistant-messages");
  const form = root.querySelector(".assistant-form");
  const input = form.querySelector("textarea");
  const statusElement = root.querySelector(".assistant-status-line");
  const voiceStateElement = root.querySelector(".assistant-voice-state");
  const voiceToggle = root.querySelector(".assistant-voice-toggle");
  const endVoiceButton = root.querySelector(".assistant-end-voice");
  const languageSelect = root.querySelector("#assistant-language");
  const historyKey = root.dataset.historyKey;
  const csrfToken = root.querySelector("[name=csrfmiddlewaretoken]").value;
  const conversationIdKey = `${historyKey}:conversation-id`;
  const liveSocketEndpoint = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContentConstrained";
  const inputSampleRate = 16000;
  const outputSampleRate = 24000;
  let history = [];
  let busy = false;
  let voiceSession = null;
  let voiceAttempt = 0;

  function createConversationId() {
    if (window.crypto && typeof window.crypto.randomUUID === "function") {
      return window.crypto.randomUUID().replace(/-/g, "");
    }
    if (window.crypto && typeof window.crypto.getRandomValues === "function") {
      return Array.from(window.crypto.getRandomValues(new Uint8Array(16)))
        .map((value) => value.toString(16).padStart(2, "0"))
        .join("");
    }
    return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  }

  function loadConversationId() {
    try {
      const stored = sessionStorage.getItem(conversationIdKey);
      if (stored && /^[A-Za-z0-9_-]{20,64}$/.test(stored)) return stored;
      const created = createConversationId();
      sessionStorage.setItem(conversationIdKey, created);
      return created;
    } catch {
      return createConversationId();
    }
  }

  const conversationId = loadConversationId();

  function joinTranscriptText(current, next) {
    if (!current) return next;
    if (!next || /\s$/.test(current) || /^[\s.,!?;:।॥]/u.test(next)) {
      return current + next;
    }
    return `${current} ${next}`;
  }

  try {
    const stored = JSON.parse(sessionStorage.getItem(historyKey) || "[]");
    if (Array.isArray(stored)) {
      history = stored.slice(-40).reduce((entries, item) => {
        const previous = entries[entries.length - 1];
        if (
          item.role === "assistant"
          && previous
          && previous.role === "assistant"
          && !item.actions
          && !item.guide_step
          && !previous.actions
          && !previous.guide_step
        ) {
          previous.text = joinTranscriptText(previous.text, item.text);
        } else {
          entries.push(item);
        }
        return entries;
      }, []);
    }
  } catch {
    history = [];
  }

  function setStatus(message, isError = false) {
    statusElement.textContent = message;
    statusElement.classList.toggle("is-error", isError);
  }

  function saveHistory() {
    try {
      sessionStorage.setItem(historyKey, JSON.stringify(history.slice(-40)));
    } catch {
      setStatus(gettext("Chat history could not be saved in this browser."));
    }
  }

  function normalizeActions(actions) {
    if (!Array.isArray(actions)) return [];
    return actions.flatMap((action) => {
      if (
        !action
        || typeof action.label !== "string"
        || typeof action.url !== "string"
      ) return [];
      let destination;
      try {
        destination = new URL(action.url, window.location.origin);
      } catch {
        return [];
      }
      if (destination.origin !== window.location.origin) return [];
      return [{
        label: action.label.slice(0, 100),
        url: `${destination.pathname}${destination.search}${destination.hash}`,
      }];
    }).slice(0, 2);
  }

  function applyEventRegistration(actionResult) {
    if (!actionResult || actionResult.type !== "event_registration") return;
    const eventId = Number(actionResult.event_id);
    if (!Number.isSafeInteger(eventId) || eventId < 1) return;
    const eventCard = document.querySelector(`[data-event-card="${eventId}"]`);
    if (!eventCard) return;

    const reserve = actionResult.registration_status === "Reserve";
    const button = document.createElement("button");
    button.type = "button";
    button.disabled = true;
    button.className = reserve ? "btn btn-warning w-100" : "btn btn-success w-100";
    button.textContent = reserve ? gettext("On Reserve List") : gettext("✓ Opted In");

    const footer = eventCard.querySelector(".card-footer");
    if (footer) footer.replaceChildren(button);
    const slots = eventCard.querySelector("[data-event-slots-left]");
    if (slots && Number.isSafeInteger(actionResult.slots_left)) {
      slots.textContent = `${actionResult.slots_left} ${gettext("left")}`;
    }
  }

  function createMessage(role, text, actions = []) {
    const wrapper = document.createElement("div");
    wrapper.className = `assistant-message ${role === "user" ? "assistant-message-user" : "assistant-message-bot"}`;
    const label = document.createElement("span");
    label.className = "assistant-message-label";
    label.textContent = role === "user" ? gettext("YOU") : gettext("OPS ASSISTANT");
    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    wrapper.append(label, paragraph);
    const safeActions = normalizeActions(actions);
    if (role !== "user" && safeActions.length) {
      const actionList = document.createElement("div");
      actionList.className = "assistant-response-actions";
      safeActions.forEach((action) => {
        const link = document.createElement("a");
        link.className = "assistant-response-action";
        link.href = action.url;
        link.textContent = action.label;
        actionList.appendChild(link);
      });
      wrapper.appendChild(actionList);
    }
    messagesElement.appendChild(wrapper);
    messagesElement.scrollTop = messagesElement.scrollHeight;
    return { wrapper, paragraph };
  }

  function appendMessage(role, text, persist = true, actions = [], guideStep = null) {
    const safeActions = normalizeActions(actions);
    const message = createMessage(role, text, safeActions);
    if (persist) {
      const entry = { role, text };
      if (safeActions.length) entry.actions = safeActions;
      if (Number.isInteger(guideStep) && guideStep >= 1 && guideStep <= 7) {
        entry.guide_step = guideStep;
      }
      history.push(entry);
      history = history.slice(-40);
      saveHistory();
    }
    return message.wrapper;
  }

  function finalizeVoiceTranscript(session, role) {
    if (role === "assistant") {
      session.transcriptBubbles.assistant = null;
      session.transcriptHistoryEntries.assistant = null;
      return;
    }

    const message = session.transcriptBubbles[role];
    if (!message) return;
    const text = message.paragraph.textContent.trim();
    if (text) {
      history.push({ role, text });
      history = history.slice(-40);
      saveHistory();
    }
    session.transcriptBubbles[role] = null;
  }

  function updateVoiceTranscript(session, role, text, isFinal, append = false) {
    if (!text || typeof text !== "string" || session !== voiceSession) return;
    let message = session.transcriptBubbles[role];
    if (!message) {
      message = createMessage(role, "");
      session.transcriptBubbles[role] = message;
    }
    message.paragraph.textContent = append
      ? joinTranscriptText(message.paragraph.textContent, text)
      : text;
    if (role === "user") {
      session.currentUserUtterance = message.paragraph.textContent.trim();
    }
    messagesElement.scrollTop = messagesElement.scrollHeight;
    if (role === "assistant" && append) {
      let entry = session.transcriptHistoryEntries.assistant;
      if (!entry) {
        entry = { role, text: "" };
        history.push(entry);
        session.transcriptHistoryEntries.assistant = entry;
      }
      entry.text = message.paragraph.textContent.trim();
      history = history.slice(-40);
      saveHistory();
    }
    if (isFinal) finalizeVoiceTranscript(session, role);
  }

  function renderHistory() {
    history.forEach((item) => {
      appendMessage(item.role, item.text, false, item.actions, item.guide_step);
    });
  }

  function setPanel(open) {
    if (open) {
      document.dispatchEvent(new CustomEvent("cdvms:assistant-open", { detail: root.id }));
    }
    panel.hidden = !open;
    launcher.hidden = open;
    root.classList.toggle("assistant-open", open);
    if (open) input.focus();
  }

  document.addEventListener("cdvms:assistant-open", (event) => {
    if (event.detail !== root.id && !panel.hidden) {
      if (voiceSession) endLiveVoiceChat();
      setPanel(false);
    }
  });

  function toggleMinimized(minimized) {
    panel.classList.toggle("is-minimized", minimized);
    const button = root.querySelector(".assistant-minimize");
    button.setAttribute(
      "aria-label",
      minimized ? gettext("Expand assistant") : gettext("Minimize assistant"),
    );
    button.textContent = minimized ? "+" : "−";
  }

  function addLoading() {
    const bubble = document.createElement("div");
    bubble.className = "assistant-message assistant-message-bot assistant-loading";
    bubble.setAttribute("aria-label", gettext("Assistant is responding"));
    bubble.innerHTML = `<span class="assistant-message-label">${gettext("OPS ASSISTANT")}</span><p><i></i><i></i><i></i></p>`;
    messagesElement.appendChild(bubble);
    messagesElement.scrollTop = messagesElement.scrollHeight;
    return bubble;
  }

  function setVoiceState(state, message, active = Boolean(voiceSession)) {
    voiceStateElement.dataset.state = state;
    const labels = {
      idle: gettext("VOICE INACTIVE"),
      connecting: gettext("CONNECTING"),
      listening: gettext("LISTENING"),
      thinking: gettext("THINKING"),
      speaking: gettext("SPEAKING"),
      error: gettext("VOICE ERROR"),
    };
    voiceStateElement.querySelector("span").textContent = labels[state] || gettext("VOICE");
    voiceToggle.setAttribute("aria-pressed", String(active));
    voiceToggle.classList.toggle("is-active", active);
    endVoiceButton.hidden = !active;
    statusElement.hidden = active && state !== "error";
    if (state === "error" && message) setStatus(message, true);
    else setStatus("");
  }

  function isCurrentSession(session) {
    return voiceSession === session && !session.closed;
  }

  function cleanupVoiceResources(session) {
    if (!session || session.closed) return;
    session.closed = true;
    finalizeVoiceTranscript(session, "assistant");
    clearTimeout(session.connectTimer);
    clearTimeout(session.turnDoneTimer);
    if (session.abortController) session.abortController.abort();
    stopOutputPlayback(session);
    if (session.processor) {
      session.processor.onaudioprocess = null;
      try { session.processor.disconnect(); } catch {}
    }
    for (const node of [session.inputSource, session.silentGain]) {
      if (node) {
        try { node.disconnect(); } catch {}
      }
    }
    if (session.stream) session.stream.getTracks().forEach((track) => track.stop());
    if (session.socket && session.socket.readyState < WebSocket.CLOSING) {
      session.socket.close(1000, "Voice chat ended");
    }
    if (session.audioContext && session.audioContext.state !== "closed") {
      session.audioContext.close().catch(() => {});
    }
  }

  function endLiveVoiceChat(message) {
    voiceAttempt += 1;
    const session = voiceSession;
    voiceSession = null;
    cleanupVoiceResources(session);
    setVoiceState(
      "idle",
      message === undefined ? defaultVoiceEndedMessage : message,
      false,
    );
  }

  function failLiveVoiceChat(session, message) {
    if (!isCurrentSession(session)) return;
    voiceSession = null;
    cleanupVoiceResources(session);
    setVoiceState("error", message, false);
  }

  function floatToPcm16(source, sourceRate) {
    const ratio = sourceRate / inputSampleRate;
    const outputLength = Math.floor(source.length / ratio);
    const pcm = new Int16Array(outputLength);
    for (let index = 0; index < outputLength; index += 1) {
      const position = index * ratio;
      const before = Math.floor(position);
      const after = Math.min(before + 1, source.length - 1);
      const fraction = position - before;
      const sample = source[before] * (1 - fraction) + source[after] * fraction;
      const clamped = Math.max(-1, Math.min(1, sample));
      pcm[index] = clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff;
    }
    return pcm;
  }

  function bufferToBase64(buffer) {
    const bytes = new Uint8Array(buffer);
    let binary = "";
    for (let offset = 0; offset < bytes.length; offset += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
    }
    return btoa(binary);
  }

  function startMicrophoneStream(session) {
    if (!isCurrentSession(session) || !session.stream || !session.audioContext) return;
    if (typeof session.audioContext.createScriptProcessor !== "function") {
      throw new Error(gettext("This browser cannot stream microphone audio to Gemini Live."));
    }
    session.inputSource = session.audioContext.createMediaStreamSource(session.stream);
    session.processor = session.audioContext.createScriptProcessor(4096, 1, 1);
    session.silentGain = session.audioContext.createGain();
    session.silentGain.gain.value = 0;
    session.processor.onaudioprocess = (event) => {
      if (
        !isCurrentSession(session)
        || !session.ready
        || !session.socket
        || session.socket.readyState !== WebSocket.OPEN
        || session.socket.bufferedAmount > 1_000_000
      ) return;
      const inputSamples = event.inputBuffer.getChannelData(0);
      const pcm = floatToPcm16(inputSamples, session.audioContext.sampleRate);
      if (pcm.length === 0) return;
      session.socket.send(JSON.stringify({
        realtimeInput: {
          audio: {
            data: bufferToBase64(pcm.buffer),
            mimeType: `audio/pcm;rate=${inputSampleRate}`,
          },
        },
      }));
    };
    session.inputSource.connect(session.processor);
    session.processor.connect(session.silentGain);
    session.silentGain.connect(session.audioContext.destination);
  }

  function stopOutputPlayback(session) {
    if (!session.outputSources) return;
    for (const source of session.outputSources) {
      try { source.stop(); } catch {}
    }
    session.outputSources.clear();
    session.nextOutputTime = 0;
  }

  function playLiveAudio(session, encodedAudio) {
    if (!isCurrentSession(session) || !session.audioContext) return;
    const binary = atob(encodedAudio);
    const sampleCount = Math.floor(binary.length / 2);
    if (!sampleCount) return;
    const audio = session.audioContext.createBuffer(1, sampleCount, outputSampleRate);
    const channel = audio.getChannelData(0);
    const view = new DataView(new ArrayBuffer(binary.length));
    for (let index = 0; index < binary.length; index += 1) {
      view.setUint8(index, binary.charCodeAt(index));
    }
    for (let index = 0; index < sampleCount; index += 1) {
      channel[index] = view.getInt16(index * 2, true) / 32768;
    }
    const source = session.audioContext.createBufferSource();
    source.buffer = audio;
    source.connect(session.audioContext.destination);
    const startAt = Math.max(session.audioContext.currentTime + 0.02, session.nextOutputTime || 0);
    session.outputSources.add(source);
    source.onended = () => session.outputSources.delete(source);
    source.start(startAt);
    session.nextOutputTime = startAt + audio.duration;
    setVoiceState("speaking", gettext("Gemini is speaking. You can interrupt at any time."));
  }

  function sendToolResponses(session, functionCalls) {
    const currentTurnText = session.currentUserUtterance || "";
    session.currentUserUtterance = "";
    const tasks = functionCalls.map(async (call) => {
      if (!call || typeof call.name !== "string" || typeof call.id !== "string") return null;
      try {
        const response = await fetch(root.dataset.liveToolUrl, {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({
            name: call.name,
            args: call.args || {},
            conversation_id: conversationId,
            current_turn_text: currentTurnText,
          }),
        });
        const result = await response.json();
        if (!response.ok) return { id: call.id, name: call.name, response: { error: result.error || gettext("Function request denied.") } };
        if (result.result && result.result.status === "registered") {
          applyEventRegistration({
            type: "event_registration",
            event_id: result.result.event_id,
            registration_status: result.result.registration_status,
            slots_left: result.result.slots_left,
          });
        }
        return { id: call.id, name: call.name, response: { result: result.result } };
      } catch {
        return { id: call.id, name: call.name, response: { error: gettext("The CDVMS data service is unavailable.") } };
      }
    });

    Promise.all(tasks).then((responses) => {
      if (!isCurrentSession(session) || session.socket.readyState !== WebSocket.OPEN) return;
      const functionResponses = responses.filter(
        (response) => response && !session.cancelledToolCalls.has(response.id),
      );
      if (!functionResponses.length) return;
      session.socket.send(JSON.stringify({ toolResponse: { functionResponses } }));
      setVoiceState("thinking", gettext("Preparing a response from authorized CDVMS data."));
    });
  }

  function scheduleListeningState(session) {
    clearTimeout(session.turnDoneTimer);
    const remaining = Math.max(0, (session.nextOutputTime || 0) - session.audioContext.currentTime);
    session.turnDoneTimer = setTimeout(() => {
      if (isCurrentSession(session)) {
        setVoiceState("listening", gettext("Listening. Speak naturally; you can interrupt Gemini."));
      }
    }, remaining * 1000 + 80);
  }

  async function handleLiveMessage(session, event) {
    if (!isCurrentSession(session)) return;
    let message;
    try {
      const raw = typeof event.data === "string" ? event.data : await event.data.text();
      message = JSON.parse(raw);
    } catch {
      failLiveVoiceChat(session, gettext("Gemini Live sent an unreadable response. Please reconnect."));
      return;
    }

    if (message.error) {
      failLiveVoiceChat(session, gettext("Gemini Live reported a session error. Check API access and limits."));
      return;
    }
    if (message.setupComplete) {
      clearTimeout(session.connectTimer);
      session.ready = true;
      try {
        startMicrophoneStream(session);
      } catch (error) {
        failLiveVoiceChat(session, error.message);
        return;
      }
      setVoiceState("listening", gettext("Listening. Speak naturally; you can interrupt Gemini."));
      return;
    }
    const content = message.serverContent;
    if (content && content.interimInputTranscription && content.interimInputTranscription.text) {
      finalizeVoiceTranscript(session, "assistant");
      updateVoiceTranscript(
        session,
        "user",
        content.interimInputTranscription.text,
        false,
      );
      setVoiceState("listening", gettext("Listening to you…"));
    }
    if (content && content.inputTranscription && content.inputTranscription.text) {
      finalizeVoiceTranscript(session, "assistant");
      updateVoiceTranscript(session, "user", content.inputTranscription.text, true);
      setVoiceState("thinking", gettext("Gemini is thinking."));
    }
    if (message.toolCall) {
      setVoiceState("thinking", gettext("Checking authorized CDVMS records."));
      sendToolResponses(session, message.toolCall.functionCalls || []);
    }
    if (message.toolCallCancellation) {
      for (const id of message.toolCallCancellation.ids || []) {
        session.cancelledToolCalls.add(id);
      }
    }

    if (!content) return;
    if (content.outputTranscription && content.outputTranscription.text) {
      updateVoiceTranscript(session, "assistant", content.outputTranscription.text, false, true);
    }
    if (content.interrupted) {
      finalizeVoiceTranscript(session, "assistant");
      stopOutputPlayback(session);
      setVoiceState("listening", gettext("Listening. Gemini was interrupted."));
    } else if (content.modelTurn && Array.isArray(content.modelTurn.parts)) {
      for (const part of content.modelTurn.parts) {
        if (part.inlineData && typeof part.inlineData.data === "string") {
          playLiveAudio(session, part.inlineData.data);
        } else if (part.text) {
          setVoiceState("speaking", gettext("Gemini is responding."));
        }
      }
    }
    if (content.turnComplete || content.waitingForInput) {
      scheduleListeningState(session);
    }
  }

  async function startLiveVoiceChat() {
    if (voiceSession) return;
    const AudioContextClass = window.AudioContext || window.webkitAudioContext;
    if (
      !window.isSecureContext
      || !navigator.mediaDevices
      || typeof navigator.mediaDevices.getUserMedia !== "function"
      || !AudioContextClass
      || !window.WebSocket
    ) {
      setVoiceState(
        "error",
        gettext("Real-time voice requires a supported browser on HTTPS or localhost."),
        false,
      );
      return;
    }

    const generation = ++voiceAttempt;
    const session = {
      generation,
      stream: null,
      audioContext: null,
      socket: null,
      abortController: null,
      processor: null,
      inputSource: null,
      silentGain: null,
      outputSources: new Set(),
      nextOutputTime: 0,
      transcriptBubbles: { user: null, assistant: null },
      transcriptHistoryEntries: { assistant: null },
      cancelledToolCalls: new Set(),
      currentUserUtterance: "",
      ready: false,
      closed: false,
      connectTimer: null,
      turnDoneTimer: null,
    };
    voiceSession = session;
    setVoiceState("connecting", gettext("Requesting microphone permission…"), true);
    try {
      session.audioContext = new AudioContextClass();
      await session.audioContext.resume();
      session.stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
      if (!isCurrentSession(session)) {
        session.stream.getTracks().forEach((track) => track.stop());
        return;
      }

      setStatus("");
      session.abortController = new AbortController();
      const tokenResponse = await fetch(root.dataset.liveTokenUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
          current_path: window.location.pathname,
          conversation_id: conversationId,
        }),
        signal: session.abortController.signal,
      });
      const tokenResult = await tokenResponse.json();
      if (!tokenResponse.ok) {
        throw new Error(tokenResult.error || gettext("Could not start Gemini Live."));
      }
      if (!isCurrentSession(session)) return;

      const socketUrl = `${liveSocketEndpoint}?access_token=${encodeURIComponent(tokenResult.token)}`;
      session.socket = new WebSocket(socketUrl);
      session.socket.onopen = () => {
        if (!isCurrentSession(session)) return;
        session.socket.send(JSON.stringify({ setup: tokenResult.setup }));
        session.connectTimer = setTimeout(() => {
          failLiveVoiceChat(session, gettext("Gemini Live setup timed out. Please try again."));
        }, 20000);
      };
      session.socket.onmessage = (event) => handleLiveMessage(session, event);
      session.socket.onerror = () => {
        failLiveVoiceChat(session, gettext("Could not connect to Gemini Live. Check your network and API access."));
      };
      session.socket.onclose = (event) => {
        if (!isCurrentSession(session)) return;
        const message = event.code === 1000
          ? gettext("Gemini Live session ended.")
          : gettext("Gemini Live closed the session. Check API limits and try again.");
        failLiveVoiceChat(session, message);
      };
    } catch (error) {
      if (!isCurrentSession(session)) return;
      const message = error.name === "NotAllowedError"
        ? gettext("Microphone permission was denied. Allow microphone access and try again.")
        : error.name === "NotFoundError"
          ? gettext("No microphone was found for this device.")
          : error.name === "NotReadableError"
            ? gettext("The microphone is busy or unavailable.")
            : error.name === "AbortError"
              ? gettext("Voice chat was cancelled.")
              : error.message || gettext("Could not start the live voice session.");
      failLiveVoiceChat(session, message);
    }
  }

  async function sendMessage(message) {
    const clean = message.trim();
    if (!clean || busy) return;
    busy = true;
    input.value = "";
    input.style.height = "";
    const previousHistory = history.slice(-8).map(({ role, text, guide_step }) => ({
      role,
      text,
      ...(Number.isInteger(guide_step) ? { guide_step } : {}),
    }));
    appendMessage("user", clean);
    const loader = addLoading();
    setStatus(gettext("Connecting to secure operations services…"));
    form.querySelector(".assistant-send").disabled = true;

    try {
      const response = await fetch(root.dataset.chatUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
          message: clean,
          history: previousHistory,
          language: languageSelect.value,
          current_path: window.location.pathname,
          conversation_id: conversationId,
        }),
      });
      const result = await response.json();
      loader.remove();
      if (!response.ok) {
        throw new Error(result.error || gettext("The assistant could not complete this request."));
      }
      applyEventRegistration(result.action_result);
      appendMessage(
        "assistant",
        result.response || gettext("No response was returned."),
        true,
        result.actions,
        result.guide_step,
      );
      setStatus(result.source === "database" ? gettext("Verified CDVMS database response") : gettext("Response received"));
    } catch (error) {
      loader.remove();
      const messageText = error instanceof TypeError
        ? gettext("Connection unavailable. Check your connection and try again.")
        : error.message;
      appendMessage("assistant", messageText);
      setStatus(messageText, true);
    } finally {
      busy = false;
      form.querySelector(".assistant-send").disabled = false;
      input.focus();
    }
  }

  launcher.addEventListener("click", () => setPanel(true));
  root.querySelector(".assistant-close").addEventListener("click", () => {
    if (voiceSession) endLiveVoiceChat();
    setPanel(false);
  });
  root.querySelector(".assistant-minimize").addEventListener("click", () => {
    toggleMinimized(!panel.classList.contains("is-minimized"));
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendMessage(input.value);
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      form.requestSubmit();
    }
  });
  input.addEventListener("input", () => {
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 104)}px`;
  });
  root.querySelectorAll("[data-prompt]").forEach((button) => {
    button.addEventListener("click", () => sendMessage(button.dataset.prompt));
  });
  voiceToggle.addEventListener("click", () => {
    if (voiceSession) endLiveVoiceChat();
    else startLiveVoiceChat();
  });
  endVoiceButton.addEventListener("click", () => endLiveVoiceChat());
  window.addEventListener("pagehide", () => {
    if (voiceSession) endLiveVoiceChat(gettext("Voice chat ended because the page was closed."));
  });
  renderHistory();
})();

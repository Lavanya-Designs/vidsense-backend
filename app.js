/* ============================================================
   VidSense — app.js
  All JavaScript: navigation, loading, chatbot (Gemini API)
   ============================================================ */

/* ──────────────────────────────────────────
   CONFIG — replace with your real keys
   ────────────────────────────────────────── */
/* No frontend API keys. Gemini is called server-side via /chat. */

/* ──────────────────────────────────────────
   APP STATE
   ────────────────────────────────────────── */
let selectedCategory  = 'Cooking';
let selectedLanguage  = '';
let videoContext      = '';
let conversationHistory = [];
let loadingInterval   = null;
let progressInterval  = null;

/* ──────────────────────────────────────────
   NAVIGATION
   ────────────────────────────────────────── */
function showScreen(id) {
  document.querySelectorAll('.screen').forEach(s => {
    s.classList.remove('active');
  });
  const target = document.getElementById(id);
  if (!target) return;
  target.classList.add('active');

  /* Update greeting on home screen */
  if (id === 'screen-2') {
    const name = localStorage.getItem('vidSenseName') || 'Friend';
    const el = document.getElementById('greeting-name');
    if (el) el.textContent = 'Welcome back, ' + name + '! 👋';
  }

  /* Scroll chat to bottom when opening VidBot */
  if (id === 'screen-6') {
    setTimeout(() => {
      const chat = document.getElementById('chat-messages');
      if (chat) chat.scrollTop = chat.scrollHeight;
    }, 50);
  }
}

/* ──────────────────────────────────────────
   SCREEN 1 — Start journey
   ────────────────────────────────────────── */
function startJourney() {
  const name = document.getElementById('user-name-input').value.trim() || 'Friend';
  localStorage.setItem('vidSenseName', name);

  /* Set personalised greeting + bot hello */
  const greet = document.getElementById('greeting-name');
  if (greet) greet.textContent = 'Welcome back, ' + name + '! 👋';

  const botHello = document.getElementById('bot-greeting');
  if (botHello) botHello.textContent =
    'Hi ' + name + '! I\'ve analyzed your video. Ask me anything about it! 🎯';

  showScreen('screen-2');
}

/* ──────────────────────────────────────────
   SCREEN 2 — Category selection
   ────────────────────────────────────────── */
function selectCategory(cat, el) {
  selectedCategory = cat;

  /* Reset all cards */
  document.querySelectorAll('.category-card').forEach(c => {
    c.style.border = '2px solid transparent';
    const badge = c.querySelector('.check-badge');
    if (badge) badge.style.display = 'none';
  });

  /* Highlight selected */
  el.style.border = '2px solid #D4A017';
  const badge = el.querySelector('.check-badge');
  if (badge) badge.style.display = 'flex';

  /* Others reveal */
  const wrapper = document.getElementById('others-input-wrapper');
  if (wrapper) wrapper.style.maxHeight = (cat === 'Others') ? '80px' : '0';
}

function goToLanguage() {
  const url = document.getElementById('yt-url').value.trim();
  if (!url) { showToast('Please paste a YouTube link first!'); return; }
  if (!url.includes('youtube.com') && !url.includes('youtu.be')) {
    showToast('Please enter a valid YouTube URL'); return;
  }
  localStorage.setItem('vidSenseURL', url);
  localStorage.setItem('vidSenseCategory', selectedCategory);
  showScreen('screen-3');
}

/* ──────────────────────────────────────────
   SCREEN 3 — Language selection
   ────────────────────────────────────────── */
function selectLanguage(lang, el) {
  selectedLanguage = lang;

  document.querySelectorAll('.lang-card').forEach(c => {
    c.style.border = '2px solid transparent';
    c.style.boxShadow = '0 4px 16px rgba(180,80,0,0.12)';
    const circle = c.querySelector('.lang-circle');
    if (circle) {
      circle.style.background = 'transparent';
      circle.style.borderColor = '#C9A97A';
      circle.textContent = '';
    }
  });

  el.style.border = '2px solid #D4A017';
  el.style.boxShadow = '0 0 20px rgba(212,160,23,0.3)';
  const circle = el.querySelector('.lang-circle');
  if (circle) {
    circle.style.background = '#D4A017';
    circle.style.borderColor = '#D4A017';
    circle.textContent = '✓';
  }

  const btn = document.getElementById('continue-btn');
  if (btn) btn.disabled = false;
}

function goToLoading() {
  if (!selectedLanguage) { showToast('Please choose a language first'); return; }
  localStorage.setItem('vidSenseLanguage', selectedLanguage);
  showScreen('screen-4');
  startLoadingAnimation();
  callBackendAPI();
}

/* ──────────────────────────────────────────
   SCREEN 4 — Loading animation
   ────────────────────────────────────────── */
const loadingTexts = [
  'Reading transcript...',
  'Understanding content...',
  'Preparing your summary...',
  'Almost ready...'
];

function startLoadingAnimation() {
  let i = 0;
  let progress = 0;
  const ring = document.getElementById('ring-progress');
  const textEl = document.getElementById('loading-text');

  if (textEl) textEl.textContent = loadingTexts[0];

  /* Text rotation */
  loadingInterval = setInterval(() => {
    i = (i + 1) % loadingTexts.length;
    if (textEl) {
      textEl.style.opacity = '0';
      setTimeout(() => {
        textEl.textContent = loadingTexts[i];
        textEl.style.opacity = '1';
      }, 400);
    }
  }, 2500);

  /* Progress ring — animates to 90% then waits for API */
  progressInterval = setInterval(() => {
    progress += 1.5;
    if (ring) ring.style.strokeDashoffset = 389.6 - (389.6 * Math.min(progress, 90) / 100);
    if (progress >= 90) clearInterval(progressInterval);
  }, 100);
}

function finishLoading() {
  /* Fill ring to 100% */
  const ring = document.getElementById('ring-progress');
  if (ring) ring.style.strokeDashoffset = '0';
  clearInterval(loadingInterval);

  setTimeout(() => {
    showScreen('screen-5');
    /* Auto-open summary card */
    toggleCard('card-summary');
  }, 120);
}

function cancelLoading() {
  clearInterval(loadingInterval);
  clearInterval(progressInterval);
  showScreen('screen-2');
}

/* ──────────────────────────────────────────
   BACKEND API CALL (FastAPI)
   ────────────────────────────────────────── */
async function callBackendAPI() {
  const url      = localStorage.getItem('vidSenseURL') || '';
  const category = localStorage.getItem('vidSenseCategory') || 'Cooking';
  const language = localStorage.getItem('vidSenseLanguage') || 'English';

  try {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), 180000);
    const response = await fetch('/analyze', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url, category, language }),
      signal: controller.signal
    });
    clearTimeout(timeoutId);

    if (!response.ok) {
      let detail = '';
      try {
        const errData = await response.json();
        detail = errData && errData.detail ? errData.detail : JSON.stringify(errData);
      } catch (e) {
        try {
          detail = await response.text();
        } catch (e2) {
          detail = '';
        }
      }
      throw new Error(detail || ('Server error ' + response.status));
    }

    const data = await response.json();

    /* Inject results into the DOM */
    injectResults(data);

    /* Set video context for VidBot */
    setVideoContext(data.context_for_bot || data.summary || '');

    /* Update video title */
    const titleEl = document.getElementById('video-title-display');
    if (titleEl && data.video_title) titleEl.textContent = data.video_title;

    finishLoading();

  } catch (err) {
    console.error('API error:', err);
    clearInterval(loadingInterval);
    const msg = (err && err.name === 'AbortError')
      ? 'Taking too long. Try a shorter video or retry now.'
      : ((err && err.message) ? err.message : 'Could not analyze video.');
    showToast(msg.length > 140 ? (msg.slice(0, 140) + '...') : msg);
    setTimeout(() => showScreen('screen-2'), 2000);
  }
}

/* ──────────────────────────────────────────
   INJECT PYTHON DATA INTO SCREEN 5
   ────────────────────────────────────────── */
function injectResults(data) {
  const category = localStorage.getItem('vidSenseCategory') || 'Cooking';
  const isCooking = (category === 'Cooking');
  const derivedAbout = data.about || data.context_for_bot || data.summary || '';
  const derivedAboutPoints = (Array.isArray(data.about_points) && data.about_points.length)
    ? data.about_points
    : (derivedAbout
        ? derivedAbout
            .split(/(?<=[.!?])\s+/)
            .map(s => s.trim())
            .filter(Boolean)
            .slice(0, 6)
        : []);
  const derivedFacts = (Array.isArray(data.amazing_facts) && data.amazing_facts.length)
    ? data.amazing_facts
    : [
        ...(Array.isArray(data.steps) ? data.steps : []),
        ...(Array.isArray(data.tips) ? data.tips : [])
      ].filter(Boolean).slice(0, 5);

  /* Show/hide cards based on category */
  document.querySelectorAll('.cooking-only').forEach(el => {
    el.style.display = isCooking ? '' : 'none';
  });
  document.querySelectorAll('.non-cooking-only').forEach(el => {
    el.style.display = isCooking ? 'none' : '';
  });

  /* Summary (always shown) */
  const summaryEl = document.getElementById('summary-content');
  if (summaryEl && data.summary) {
    summaryEl.innerHTML = '<p class="summary-text">' + escapeHtml(data.summary) + '</p>';
  }

  if (isCooking) {
    /* Ingredients */
    const ingredientsEl = document.getElementById('ingredients-content');
    if (ingredientsEl && data.ingredients && data.ingredients.length) {
      ingredientsEl.innerHTML = data.ingredients.map(item =>
        '<div class="ingredient-row">' +
          '<span class="ingredient-name">' + escapeHtml(item.name) + '</span>' +
          '<span class="ingredient-qty">' + escapeHtml(item.qty) + '</span>' +
        '</div>'
      ).join('');
    }

    /* Steps */
    const stepsEl = document.getElementById('steps-content');
    if (stepsEl && data.steps && data.steps.length) {
      stepsEl.innerHTML = data.steps.map((step, i) =>
        '<div class="step-row">' +
          '<span class="step-number">' + (i + 1) + '</span>' +
          '<span class="step-text">' + escapeHtml(step) + '</span>' +
        '</div>'
      ).join('');
    }

    /* Tips */
    const tipsEl = document.getElementById('tips-content');
    if (tipsEl && data.tips && data.tips.length) {
      tipsEl.innerHTML = data.tips.map(tip =>
        '<div class="tip-row">' +
          '<span class="tip-bullet">✦</span>' +
          '<span class="tip-text">' + escapeHtml(tip) + '</span>' +
        '</div>'
      ).join('');
    }
  } else {
    /* About */
    const aboutEl = document.getElementById('about-content');
    if (aboutEl) {
      const points = (derivedAboutPoints.length ? derivedAboutPoints : ['No details found for this video.']);
      aboutEl.innerHTML = points.map(point =>
        '<div class="about-point-row">' +
          '<span class="about-point-bullet">•</span>' +
          '<span class="about-point-text">' + escapeHtml(point) + '</span>' +
        '</div>'
      ).join('');
    }

    /* Amazing Facts */
    const factsEl = document.getElementById('facts-content');
    if (factsEl) {
      factsEl.innerHTML = (derivedFacts.length ? derivedFacts : ['No amazing facts available for this video.']).map(fact =>
        '<div class="tip-row">' +
          '<span class="tip-bullet">⚡</span>' +
          '<span class="tip-text">' + escapeHtml(fact) + '</span>' +
        '</div>'
      ).join('');
    }
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/* ──────────────────────────────────────────
   SCREEN 5 — Card expand / collapse
   ────────────────────────────────────────── */
function toggleCard(cardId) {
  const body    = document.getElementById('body-' + cardId);
  const chevron = document.getElementById('chevron-' + cardId);
  if (!body) return;
  const isOpen = body.classList.contains('open');
  body.classList.toggle('open', !isOpen);
  if (chevron) chevron.style.transform = isOpen ? 'rotate(0deg)' : 'rotate(180deg)';
}

/* ──────────────────────────────────────────
   SCREEN 6 — VidBot (Gemini API)
   ────────────────────────────────────────── */
function setVideoContext(text) {
  videoContext = text;
  conversationHistory = []; /* reset history for new video */
}

async function sendToVidBot(userMessage) {
  if (!userMessage || !userMessage.trim()) return;

  const inputEl = document.getElementById('chat-input');
  if (inputEl) inputEl.value = '';

  appendUserBubble(userMessage);
  showTypingIndicator();

  conversationHistory.push({ role: 'user', content: userMessage });

  try {
    const response = await fetch('/chat', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json'
      },
      body: JSON.stringify({
        message: userMessage,
        history: conversationHistory,
        system_prompt: buildBotSystemPrompt()
      })
    });

    if (!response.ok) throw new Error('Chat API error ' + response.status);

    const data = await response.json();
    hideTypingIndicator();

    const reply = data?.reply || 'Sorry, I could not generate a response right now.';
    conversationHistory.push({ role: 'assistant', content: reply });
    appendBotBubble(reply);

  } catch (err) {
    console.error('VidBot error:', err);
    hideTypingIndicator();
    appendBotBubble('Sorry, I could not connect. Please check your API key and internet connection.');
  }
}

function buildBotSystemPrompt() {
  const lang = localStorage.getItem('vidSenseLanguage') || 'English';
  const name = localStorage.getItem('vidSenseName') || 'Friend';
  return (
    'You are VidBot, a warm, friendly, and knowledgeable video assistant inside the VidSense app.\n' +
    'User name: ' + name + '.\n' +
    'User preferred language: ' + lang + '.\n' +
    'Video context (what was in the video): ' + (videoContext || 'Not available yet. Answer helpfully and generally.') + '\n\n' +
    'Rules:\n' +
    '- Always reply in the same language the user writes in.\n' +
    '- If they write Tamil, reply in Tamil. Hindi → Hindi. Telugu → Telugu. English → English.\n' +
    '- Be concise, warm, and accurate.\n' +
    '- If asked about the video, use the video context above.\n' +
    '- Never make up facts not in the context.\n' +
    '- Keep responses under 200 words unless the question needs more detail.'
  );
}

function appendUserBubble(text) {
  const div = document.createElement('div');
  div.className = 'user-bubble';
  div.textContent = text;
  const chat = document.getElementById('chat-messages');
  const indicator = document.getElementById('typing-indicator');
  if (chat) chat.insertBefore(div, indicator);
  scrollChat();
}

function appendBotBubble(text) {
  const wrapper = document.createElement('div');
  wrapper.className = 'bot-wrapper';
  wrapper.innerHTML =
    '<div class="bot-avatar">🤖</div>' +
    '<div class="bot-bubble">' + text.replace(/\n/g, '<br>') + '</div>';
  const chat = document.getElementById('chat-messages');
  const indicator = document.getElementById('typing-indicator');
  if (chat) chat.insertBefore(wrapper, indicator);
  scrollChat();
}

function showTypingIndicator() {
  const el = document.getElementById('typing-indicator');
  if (el) el.style.display = 'flex';
  scrollChat();
}

function hideTypingIndicator() {
  const el = document.getElementById('typing-indicator');
  if (el) el.style.display = 'none';
}

function scrollChat() {
  const chat = document.getElementById('chat-messages');
  if (chat) setTimeout(() => { chat.scrollTop = chat.scrollHeight; }, 50);
}

/* ──────────────────────────────────────────
   UTILITY — Toast notification
   ────────────────────────────────────────── */
function showToast(msg) {
  const existing = document.querySelector('.toast');
  if (existing) existing.remove();
  const toast = document.createElement('div');
  toast.className = 'toast';
  toast.textContent = msg;
  document.body.appendChild(toast);
  setTimeout(() => toast.remove(), 3000);
}

/* ──────────────────────────────────────────
   INIT — on page load
   ────────────────────────────────────────── */
window.addEventListener('DOMContentLoaded', () => {
  /* Restore name if user has been here before */
  const saved = localStorage.getItem('vidSenseName');
  if (saved) {
    const input = document.getElementById('user-name-input');
    if (input) input.value = saved;
    const greet = document.getElementById('greeting-name');
    if (greet) greet.textContent = 'Welcome back, ' + saved + '! 👋';
    const botHello = document.getElementById('bot-greeting');
    if (botHello) botHello.textContent =
      'Hi ' + saved + '! I\'ve analyzed your video. Ask me anything about it! 🎯';
  }

  /* Others wrapper starts at 0 height */
  const wrapper = document.getElementById('others-input-wrapper');
  if (wrapper) {
    wrapper.style.maxHeight = '0';
    wrapper.style.overflow = 'hidden';
    wrapper.style.transition = 'max-height 0.35s ease';
  }
});

const express = require('express');
const fs = require('fs');
const path = require('path');

const app = express();
const PORT = 3000;
const SOURCE = path.join(__dirname, 'news_consolidated_output.json');
const OUTPUT = path.join(__dirname, 'questions_output.json');

app.use(express.json());
app.use(express.static(__dirname));

function readJSON(filePath) {
  try { return JSON.parse(fs.readFileSync(filePath, 'utf8')); }
  catch { return []; }
}

// Merge source (truth for topics/articles) with saved questions.
// Supports old single-question format (question: string) for backward compat.
function toArray(val) {
  if (Array.isArray(val)) return val;
  if (typeof val === 'string' && val.trim()) return [val.trim()];
  return [];
}

function merge(source, saved) {
  const savedByTopic = new Map(saved.map(t => [t.topic, t]));
  return source.map(topic => {
    const s = savedByTopic.get(topic.topic);
    const savedArticles = new Map((s?.articles || []).map(a => [a.article_url, toArray(a.questions ?? a.question)]));
    return {
      ...topic,
      questions: toArray(s?.questions ?? s?.question),
      articles: topic.articles.map(a => ({
        ...a,
        questions: savedArticles.get(a.article_url) ?? []
      }))
    };
  });
}

// SSE clients
const clients = new Set();

app.get('/api/events', (req, res) => {
  res.writeHead(200, {
    'Content-Type': 'text/event-stream',
    'Cache-Control': 'no-cache',
    'Connection': 'keep-alive'
  });
  clients.add(res);
  req.on('close', () => clients.delete(res));
});

function broadcast(data) {
  const msg = `data: ${JSON.stringify(data)}\n\n`;
  clients.forEach(c => c.write(msg));
}

// Watch news_consolidated_output.json for new topics/articles
function snapshot() {
  const src = readJSON(SOURCE);
  return {
    topics: new Set(src.map(t => t.topic)),
    articles: new Set(src.flatMap(t => t.articles.map(a => a.article_url)))
  };
}
let prev = snapshot();

fs.watch(SOURCE, (event) => {
  if (event !== 'change') return;
  setTimeout(() => {
    const curr = snapshot();
    const newTopics = [...curr.topics].filter(t => !prev.topics.has(t));
    const newArticles = [...curr.articles].filter(u => !prev.articles.has(u));
    prev = curr;
    if (newTopics.length || newArticles.length) {
      broadcast({
        type: 'update',
        data: merge(readJSON(SOURCE), readJSON(OUTPUT)),
        newTopics,
        newArticles
      });
    }
  }, 200);
});

app.get('/api/data', (req, res) => {
  res.json(merge(readJSON(SOURCE), readJSON(OUTPUT)));
});

app.post('/api/questions/add', (req, res) => {
  const { topicKey, articleUrl, question } = req.body;
  if (!question?.trim()) return res.status(400).json({ error: 'Empty question' });

  const merged = merge(readJSON(SOURCE), readJSON(OUTPUT));
  const topic = merged.find(t => t.topic === topicKey);
  if (!topic) return res.status(404).json({ error: 'Topic not found' });

  if (articleUrl) {
    const article = topic.articles.find(a => a.article_url === articleUrl);
    if (!article) return res.status(404).json({ error: 'Article not found' });
    article.questions = [...article.questions, question.trim()];
  } else {
    topic.questions = [...topic.questions, question.trim()];
  }

  fs.writeFileSync(OUTPUT, JSON.stringify(merged, null, 2));
  res.json({ ok: true });
});

app.post('/api/questions/remove', (req, res) => {
  const { topicKey, articleUrl, index } = req.body;

  const merged = merge(readJSON(SOURCE), readJSON(OUTPUT));
  const topic = merged.find(t => t.topic === topicKey);
  if (!topic) return res.status(404).json({ error: 'Topic not found' });

  if (articleUrl) {
    const article = topic.articles.find(a => a.article_url === articleUrl);
    if (!article) return res.status(404).json({ error: 'Article not found' });
    article.questions = article.questions.filter((_, i) => i !== index);
  } else {
    topic.questions = topic.questions.filter((_, i) => i !== index);
  }

  fs.writeFileSync(OUTPUT, JSON.stringify(merged, null, 2));
  res.json({ ok: true });
});

app.listen(PORT, () => {
  console.log(`News Question Builder running at http://localhost:${PORT}`);
});

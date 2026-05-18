const express = require('express');
const fs = require('fs');
const path = require('path');
const Database = require('better-sqlite3');

const app = express();
const PORT = 3000;
const DB_PATH = path.join(__dirname, 'agentboard.db');
const SENTINEL = path.join(__dirname, '.consolidate_ts');

app.use(express.json());
app.use(express.static(__dirname));

const db = new Database(DB_PATH);
db.pragma('journal_mode = WAL');
db.pragma('foreign_keys = ON');
db.exec(`
  CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    cluster_topic TEXT NOT NULL,
    article_url TEXT,
    question TEXT NOT NULL
  )
`);
db.exec(`CREATE INDEX IF NOT EXISTS idx_q_topic ON questions(cluster_topic)`);

function getData() {
  const clusters = db.prepare(`
    SELECT c.id, c.topic, COUNT(ca.article_id) AS article_count
    FROM clusters c
    LEFT JOIN cluster_articles ca ON ca.cluster_id = c.id
    GROUP BY c.id
    ORDER BY c.id
  `).all();

  return clusters.map(cluster => {
    const topicQuestions = db.prepare(`
      SELECT question FROM questions
      WHERE cluster_topic = ? AND article_url IS NULL
      ORDER BY id
    `).all(cluster.topic).map(r => r.question);

    const articles = db.prepare(`
      SELECT a.headline, a.date_published, a.article_body, a.article_url, a.date_ingested
      FROM articles a
      JOIN cluster_articles ca ON ca.article_id = a.id
      WHERE ca.cluster_id = ?
      ORDER BY a.date_published DESC
    `).all(cluster.id).map(article => ({
      ...article,
      questions: db.prepare(`
        SELECT question FROM questions
        WHERE cluster_topic = ? AND article_url = ?
        ORDER BY id
      `).all(cluster.topic, article.article_url).map(r => r.question)
    }));

    return {
      topic: cluster.topic,
      article_count: cluster.article_count,
      questions: topicQuestions,
      articles
    };
  });
}

function snapshot() {
  try {
    const topics = new Set(db.prepare('SELECT topic FROM clusters').all().map(r => r.topic));
    const articles = new Set(db.prepare('SELECT article_url FROM articles').all().map(r => r.article_url));
    return { topics, articles };
  } catch {
    return { topics: new Set(), articles: new Set() };
  }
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

// Watch the sentinel file that consolidate.py touches after each run.
// Watching the SQLite file directly is unreliable in WAL mode.
let prev = snapshot();

if (!fs.existsSync(SENTINEL)) fs.writeFileSync(SENTINEL, '');

fs.watch(SENTINEL, () => {
  setTimeout(() => {
    const curr = snapshot();
    const newTopics = [...curr.topics].filter(t => !prev.topics.has(t));
    const newArticles = [...curr.articles].filter(u => !prev.articles.has(u));
    prev = curr;
    if (newTopics.length || newArticles.length) {
      broadcast({
        type: 'update',
        data: getData(),
        newTopics,
        newArticles
      });
    }
  }, 200);
});

app.get('/api/data', (req, res) => {
  res.json(getData());
});

app.post('/api/questions/add', (req, res) => {
  const { topicKey, articleUrl, question } = req.body;
  if (!question?.trim()) return res.status(400).json({ error: 'Empty question' });

  const cluster = db.prepare('SELECT id FROM clusters WHERE topic = ?').get(topicKey);
  if (!cluster) return res.status(404).json({ error: 'Topic not found' });

  if (articleUrl) {
    const article = db.prepare('SELECT id FROM articles WHERE article_url = ?').get(articleUrl);
    if (!article) return res.status(404).json({ error: 'Article not found' });
  }

  db.prepare('INSERT INTO questions (cluster_topic, article_url, question) VALUES (?, ?, ?)')
    .run(topicKey, articleUrl || null, question.trim());

  res.json({ ok: true });
});

app.post('/api/questions/remove', (req, res) => {
  const { topicKey, articleUrl, index } = req.body;

  const rows = articleUrl
    ? db.prepare('SELECT id FROM questions WHERE cluster_topic = ? AND article_url = ? ORDER BY id').all(topicKey, articleUrl)
    : db.prepare('SELECT id FROM questions WHERE cluster_topic = ? AND article_url IS NULL ORDER BY id').all(topicKey);

  if (index < 0 || index >= rows.length) {
    return res.status(404).json({ error: 'Question not found' });
  }

  db.prepare('DELETE FROM questions WHERE id = ?').run(rows[index].id);
  res.json({ ok: true });
});

app.listen(PORT, () => {
  console.log(`News Question Builder running at http://localhost:${PORT}`);
});

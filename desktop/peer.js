// Device-to-device sync on the same network, used only while the sync server can't be reached.
// Same protocol as the Android app (app/src/main/java/com/tajmi3/app/PeerSync.kt):
//   UDP broadcast on port 47621 every 3s: {"a":"tajmi3","id","t":account tag,"p":tcp port,"n":name,"h":blob hash}
//   TCP: "GET <tag>\n" → the encrypted blob (the page encrypts it with the account key, we never see the data)
const dgram = require('dgram');
const net = require('net');
const os = require('os');
const crypto = require('crypto');

const PORT = 47621, MAX = 32 * 1024 * 1024;
// anyone on the Wi-Fi can send us packets: keep what a stranger can make us do small
const MAX_PEERS = 16, MAX_CONNS = 8, MAX_WAITING = 4, DEADLINE = 60000;
// only addresses of a local network, so a faked packet can't point us at a machine on the internet
const local = ip => /^(10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/.test(ip);

module.exports = function createPeer(onPeers) {
  const id = crypto.randomBytes(4).toString('hex');
  const name = String(os.hostname() || 'PC').slice(0, 40);
  let tag = '', blob = Buffer.alloc(0), hash = '', running = false;
  let udp = null, tcp = null, timer = null;
  const peers = new Map(), got = new Map(), fetched = new Map();

  function set(data) { blob = Buffer.from(String(data), 'utf8'); hash = crypto.createHash('sha256').update(blob).digest('hex').slice(0, 12); }

  function targets() {
    const out = new Set(['255.255.255.255']);
    for (const list of Object.values(os.networkInterfaces())) for (const a of list || []) {
      if (a.family !== 'IPv4' || a.internal || !a.netmask) continue;
      const ip = a.address.split('.').map(Number), m = a.netmask.split('.').map(Number);
      out.add(ip.map((b, i) => (b & m[i]) | (~m[i] & 255)).join('.'));
    }
    return [...out];
  }

  function beacon() {
    if (!udp || !tcp || !tcp.address()) return;
    const msg = Buffer.from(JSON.stringify({ a: 'tajmi3', id, t: tag, p: tcp.address().port, n: name, h: hash }));
    for (const ip of targets()) { try { udp.send(msg, PORT, ip); } catch (e) {} }
  }

  function start(newTag, data) {
    tag = String(newTag); set(data);
    if (running) return;
    running = true;
    tcp = net.createServer(s => {
      let line = '';
      s.setTimeout(5000, () => s.destroy());
      const end = setTimeout(() => s.destroy(), DEADLINE);
      s.on('close', () => clearTimeout(end));
      s.on('error', () => {});
      s.on('data', d => {
        line += d.toString('utf8');
        const i = line.indexOf('\n');
        if (i < 0) { if (line.length > 100) s.destroy(); return; }
        if (line.slice(0, i).trim() === 'GET ' + tag && tag) s.end(blob); else s.destroy();
      });
    });
    tcp.on('error', () => {});
    tcp.maxConnections = MAX_CONNS;
    tcp.listen(0);
    udp = dgram.createSocket({ type: 'udp4', reuseAddr: true });
    udp.on('error', () => {});
    udp.on('message', (m, r) => {
      try {
        const j = JSON.parse(m.toString('utf8'));
        if (j.a !== 'tajmi3' || j.id === id || j.t !== tag) return;
        const pid = String(j.id || '').slice(0, 16), port = +j.p;
        if (!pid || !Number.isInteger(port) || port < 1024 || port > 65535 || !local(r.address)) return;
        if (!peers.has(pid) && peers.size >= MAX_PEERS) return;
        peers.set(pid, { ip: r.address, port, name: String(j.n || '').slice(0, 40), hash: String(j.h || '').slice(0, 64), seen: Date.now() });
      } catch (e) {}
    });
    udp.bind(PORT, () => { try { udp.setBroadcast(true); } catch (e) {} });
    timer = setInterval(beacon, 3000);
    setTimeout(beacon, 500);
  }

  function stop() {
    running = false;
    clearInterval(timer); timer = null;
    try { udp && udp.close(); } catch (e) {}
    try { tcp && tcp.close(); } catch (e) {}
    udp = tcp = null; peers.clear(); got.clear(); fetched.clear();
  }

  function fetchOne(pid, p) {
    return new Promise(res => {
      const chunks = []; let size = 0, done = false;
      const fin = ok => { if (done) return; done = true; clearTimeout(end); if (ok && size) { fetched.set(pid, { n: p.name, b: Buffer.concat(chunks).toString('utf8') }); got.set(pid, p.hash); } res(); };
      const s = net.connect({ host: p.ip, port: p.port, timeout: 15000 }, () => s.write('GET ' + tag + '\n'));
      const end = setTimeout(() => { s.destroy(); fin(false); }, DEADLINE);
      s.on('data', d => { size += d.length; if (size > MAX) { s.destroy(); fin(false); } else chunks.push(d); });
      s.on('end', () => fin(true));
      s.on('timeout', () => { s.destroy(); fin(false); });
      s.on('error', () => fin(false));
      s.on('close', () => fin(true));
    });
  }

  async function scan() {
    if (!running) return;
    const now = Date.now();
    for (const [k, p] of peers) if (now - p.seen > 20000) peers.delete(k);
    const want = [...peers].filter(([k, p]) => got.get(k) !== p.hash).slice(0, Math.max(0, MAX_WAITING - fetched.size));
    await Promise.all(want.map(([k, p]) => fetchOne(k, p)));
    onPeers(peers.size);
  }

  function take() { const a = [...fetched.values()]; fetched.clear(); return JSON.stringify(a); }

  return { start, set, stop, scan, take };
};

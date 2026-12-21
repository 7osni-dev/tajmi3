package com.tajmi3.app

import android.content.Context
import android.net.wifi.WifiManager
import android.os.Build
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.Semaphore
import kotlin.concurrent.thread

/**
 * Device-to-device sync on the same Wi-Fi, used only while the sync server can't be reached.
 *
 * - Every few seconds each device sends a small UDP broadcast: "I am tajmi3, account tag X, my port is P".
 * - Each device keeps its latest data (already encrypted by the page with the account's key) and hands it
 *   to any device that asks for it over a plain TCP socket: "GET <tag>\n" → the encrypted blob.
 * - The page decrypts what it gets and keeps the newest copy (same rule as the server).
 * Nothing here can read the data: without the account key the blob is just noise, and a blob made without the key
 * is thrown away by the page. Anyone on the Wi-Fi can still send us packets, so the limits below keep what a
 * stranger can make us do small.
 */
class PeerSync(private val ctx: Context, private val onPeers: (Int) -> Unit) {

    private data class Peer(val ip: String, val port: Int, val name: String, val hash: String, var seen: Long)

    private val id = UUID.randomUUID().toString().substring(0, 8)
    private val name = (Build.MODEL ?: "Android").take(40)
    private val peers = ConcurrentHashMap<String, Peer>()   // by peer id
    private val gotHash = ConcurrentHashMap<String, String>() // last blob hash fetched per peer
    private val fetched = ConcurrentHashMap<String, JSONObject>()

    @Volatile private var tag = ""
    @Volatile private var blob: ByteArray = ByteArray(0)
    @Volatile private var blobHash = ""
    @Volatile private var running = false
    private val conns = Semaphore(MAX_CONNS)
    private var udp: DatagramSocket? = null
    private var tcp: ServerSocket? = null
    private var lock: WifiManager.MulticastLock? = null

    @Synchronized
    fun start(newTag: String, data: String) {
        tag = newTag
        set(data)
        if (running) return
        running = true
        try {
            val wm = ctx.applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            lock = wm.createMulticastLock("tajmi3-peers").apply { setReferenceCounted(false); acquire() }
        } catch (e: Exception) {
        }
        try {
            tcp = ServerSocket(0)
        } catch (e: Exception) {
            running = false
            return
        }
        try {
            udp = DatagramSocket(null).apply {
                reuseAddress = true
                broadcast = true
                bind(InetSocketAddress(PORT))
            }
        } catch (e: Exception) {
            // port taken: we can still announce ourselves and answer, just not hear others
            udp = try { DatagramSocket().apply { broadcast = true } } catch (x: Exception) { null }
        }
        thread(name = "tajmi3-serve", isDaemon = true) { serve() }
        thread(name = "tajmi3-listen", isDaemon = true) { listen() }
        thread(name = "tajmi3-beacon", isDaemon = true) { beacon() }
    }

    fun set(data: String) {
        val b = data.toByteArray(Charsets.UTF_8)
        blob = b
        blobHash = sha(b).take(12)
    }

    @Synchronized
    fun stop() {
        running = false
        try { udp?.close() } catch (e: Exception) {}
        try { tcp?.close() } catch (e: Exception) {}
        try { lock?.release() } catch (e: Exception) {}
        udp = null; tcp = null; lock = null
        peers.clear(); gotHash.clear(); fetched.clear()
    }

    /** Ask every device seen lately for its data (only if it changed). Calls onPeers(count) when done. */
    fun scan() {
        if (!running) return
        thread(isDaemon = true) {
            val now = System.currentTimeMillis()
            peers.values.removeIf { now - it.seen > 20_000 }
            for ((pid, p) in peers) {
                if (gotHash[pid] == p.hash) continue
                if (fetched.size >= MAX_WAITING) break
                val end = System.currentTimeMillis() + DEADLINE_MS
                try {
                    Socket().use { s ->
                        s.connect(InetSocketAddress(p.ip, p.port), 4000)
                        s.soTimeout = 15000
                        s.getOutputStream().apply { write("GET $tag\n".toByteArray()); flush() }
                        val out = ByteArrayOutputStream()
                        val buf = ByteArray(64 * 1024)
                        val ins = s.getInputStream()
                        while (true) {
                            val n = ins.read(buf)
                            if (n < 0) break
                            out.write(buf, 0, n)
                            if (out.size() > MAX) throw IllegalStateException("too big")
                            if (System.currentTimeMillis() > end) throw IllegalStateException("too slow")
                        }
                        if (out.size() > 0) {
                            fetched[pid] = JSONObject().put("n", p.name).put("b", out.toString("UTF-8"))
                            gotHash[pid] = p.hash
                        }
                    }
                } catch (e: Exception) {
                }
            }
            onPeers(peers.size)
        }
    }

    /** New data fetched since the last call, as a JSON array [{n: device name, b: encrypted blob}]. */
    fun take(): String {
        val a = JSONArray()
        for (k in fetched.keys.toList()) fetched.remove(k)?.let { a.put(it) }
        return a.toString()
    }

    private fun serve() {
        val srv = tcp ?: return
        while (running) {
            val s = try { srv.accept() } catch (e: Exception) { break }
            if (!conns.tryAcquire()) {
                try { s.close() } catch (e: Exception) {}
                continue
            }
            thread(isDaemon = true) {
                try {
                    s.use {
                        it.soTimeout = 5000
                        val end = System.currentTimeMillis() + 10_000
                        val line = StringBuilder()
                        val ins = it.getInputStream()
                        while (line.length < 100 && System.currentTimeMillis() < end) {
                            val c = ins.read()
                            if (c < 0 || c == '\n'.code) break
                            line.append(c.toChar())
                        }
                        if (line.toString().trim() == "GET $tag" && tag.isNotEmpty()) {
                            it.getOutputStream().apply { write(blob); flush() }
                        }
                    }
                } catch (e: Exception) {
                } finally {
                    conns.release()
                }
            }
        }
    }

    private fun listen() {
        val sock = udp ?: return
        val buf = ByteArray(2048)
        while (running) {
            try {
                val pk = DatagramPacket(buf, buf.size)
                sock.receive(pk)
                val j = JSONObject(String(pk.data, 0, pk.length, Charsets.UTF_8))
                if (j.optString("a") != "tajmi3" || j.optString("id") == id || j.optString("t") != tag) continue
                val pid = j.optString("id").take(16)
                val port = j.optInt("p")
                // a local network address only, so a faked packet can't point us at a machine on the internet
                if (pid.isEmpty() || port !in 1024..65535) continue
                if (!pk.address.isSiteLocalAddress && !pk.address.isLinkLocalAddress) continue
                if (!peers.containsKey(pid) && peers.size >= MAX_PEERS) continue
                peers[pid] = Peer(
                    pk.address.hostAddress ?: continue, port, j.optString("n").take(40),
                    j.optString("h").take(64), System.currentTimeMillis()
                )
            } catch (e: Exception) {
                if (!running) break
            }
        }
    }

    private fun beacon() {
        while (running) {
            try {
                val msg = JSONObject()
                    .put("a", "tajmi3").put("id", id).put("t", tag).put("p", tcp?.localPort ?: 0)
                    .put("n", name).put("h", blobHash).toString().toByteArray()
                for (addr in targets()) {
                    try { udp?.send(DatagramPacket(msg, msg.size, addr, PORT)) } catch (e: Exception) {}
                }
            } catch (e: Exception) {
            }
            try { Thread.sleep(3000) } catch (e: InterruptedException) { break }
        }
    }

    private fun targets(): List<InetAddress> {
        val out = mutableListOf<InetAddress>()
        try {
            for (ni in NetworkInterface.getNetworkInterfaces()) {
                if (!ni.isUp || ni.isLoopback) continue
                for (ia in ni.interfaceAddresses) ia.broadcast?.let { out.add(it) }
            }
        } catch (e: Exception) {
        }
        try { out.add(InetAddress.getByName("255.255.255.255")) } catch (e: Exception) {}
        return out.distinct()
    }

    private fun sha(b: ByteArray) =
        MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }

    companion object {
        const val PORT = 47621
        private const val MAX = 32 * 1024 * 1024
        private const val MAX_PEERS = 16
        private const val MAX_CONNS = 8
        private const val MAX_WAITING = 4       // blobs fetched but not yet read by the page
        private const val DEADLINE_MS = 60_000L
    }
}

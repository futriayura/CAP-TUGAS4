# Simulasi CAP Theorem dengan Docker

Simulasi cluster **5-node key-value store terdistribusi** yang mendemonstrasikan
trade-off **CAP Theorem**: dari tiga properti **Consistency (C)**,
**Availability (A)**, dan **Partition Tolerance (P)**, sebuah sistem
terdistribusi hanya bisa menjamin **dua** secara penuh ketika terjadi
partisi jaringan.

Karena partisi jaringan (P) di dunia nyata tidak bisa dihindari, pilihan
sebenarnya ada pada **CP** vs **AP**:

- **CP (Consistency + Partition Tolerance)** — saat partisi terjadi, node
  yang tidak bisa mencapai mayoritas (quorum) akan **menolak** read/write
  (HTTP 503) daripada memberi data yang mungkin tidak konsisten.
- **AP (Availability + Partition Tolerance)** — saat partisi terjadi, semua
  node tetap **menerima** read/write secara lokal, tapi data antar sisi
  partisi bisa **berbeda (split-brain)** sampai partisi sembuh.

## Struktur Proyek

```
cap-sim/
├── docker-compose.yml      # 5 node + 1 controller
├── .env                    # MODE=CP (ganti ke AP untuk bandingkan)
├── node/
│   ├── app.py               # Logika node (Flask): write, read, quorum, partisi
│   ├── requirements.txt
│   └── Dockerfile
└── controller/
    ├── cap_demo.py           # CLI interaktif untuk mengontrol simulasi
    ├── requirements.txt
    └── Dockerfile
```

## Cara Menjalankan

1. Pastikan Docker & Docker Compose terpasang.
2. Masuk ke folder proyek:
   ```bash
   cd cap-sim
   ```
3. Build & jalankan cluster (default mode = CP, lihat file `.env`):
   ```bash
   docker compose up --build -d
   ```
4. Masuk ke controller interaktif:
   ```bash
   docker compose run --rm controller
   ```

5. Di menu controller, pilih **opsi 7 (Run automated demo)** untuk langsung
   melihat skenario lengkap: write → partition → write/read di kedua sisi →
   heal → re-read.

   Atau eksplorasi manual lewat menu 1–6: cek health, tulis key, baca key,
   lihat state semua node, buat partisi custom, dan heal partisi.

6. Untuk membandingkan dengan mode **AP**, edit `.env`:
   ```
   MODE=AP
   ```
   lalu rebuild:
   ```bash
   docker compose down
   docker compose up --build -d
   docker compose run --rm controller
   ```
   Jalankan demo otomatis (opsi 7) lagi dan bandingkan hasilnya dengan mode CP.

7. Hentikan & bersihkan:
   ```bash
   docker compose down
   ```

## Mengakses Node Langsung dari Host (opsional)

Setiap node juga ter-expose ke host di port 8001–8005, jadi bisa dipanggil
langsung dengan `curl`:

```bash
curl http://localhost:8001/health
curl -X POST http://localhost:8001/write -H "Content-Type: application/json" \
     -d '{"key":"x","value":"hello"}'
curl http://localhost:8001/read/x

# Simulasikan partisi: node1 & node2 tidak bisa menjangkau node3,4,5
curl -X POST http://localhost:8001/partition -H "Content-Type: application/json" \
     -d '{"isolate":["node3","node4","node5"]}'
curl -X POST http://localhost:8002/partition -H "Content-Type: application/json" \
     -d '{"isolate":["node3","node4","node5"]}'
curl -X POST http://localhost:8003/partition -H "Content-Type: application/json" \
     -d '{"isolate":["node1","node2"]}'
curl -X POST http://localhost:8004/partition -H "Content-Type: application/json" \
     -d '{"isolate":["node1","node2"]}'
curl -X POST http://localhost:8005/partition -H "Content-Type: application/json" \
     -d '{"isolate":["node1","node2"]}'

# Sembuhkan partisi
curl -X POST http://localhost:8001/heal
curl -X POST http://localhost:8002/heal
curl -X POST http://localhost:8003/heal
curl -X POST http://localhost:8004/heal
curl -X POST http://localhost:8005/heal
```

## Bagaimana Simulasi Ini Bekerja

- Cluster terdiri dari **5 node** (`node1`...`node5`), quorum mayoritas = **3 dari 5**.
- Partisi jaringan **disimulasikan secara software** (bukan iptables/netem):
  setiap node menyimpan daftar peer yang sedang "tidak terjangkau". Endpoint
  `/partition` mengatur daftar ini, `/heal` mengosongkannya kembali.
- **Mode CP**: `write` melakukan replikasi sinkron ke semua peer yang
  terjangkau; jika ack yang diterima (termasuk diri sendiri) kurang dari
  quorum, request **ditolak (503)**. `read` melakukan quorum read serupa.
- **Mode AP**: `write` langsung commit lokal dan mengembalikan sukses, lalu
  mereplikasi secara asinkron ke peer yang terjangkau (fire-and-forget).
  `read` selalu menjawab dari data lokal, walau mungkin basi (stale) atau
  berbeda dari node lain.
- Setiap node menyimpan versi (`version`) per key untuk mendeteksi data mana
  yang lebih baru saat replikasi/penyembuhan partisi.

## Skenario yang Bisa Dicoba

1. **Tanpa partisi**: tulis & baca dari node mana saja — semua konsisten.
2. **CP + partisi**: tulis di sisi minoritas → ditolak (503). Tulis di sisi
   mayoritas → berhasil. Ini menunjukkan sistem memilih **Consistency**
   dengan mengorbankan **Availability** di sisi minoritas.
3. **AP + partisi**: tulis nilai berbeda di kedua sisi partisi pada key yang
   sama → keduanya berhasil (200 OK), tapi nilainya **berbeda (split-brain)**.
   Ini menunjukkan sistem memilih **Availability** dengan mengorbankan
   **Consistency**.
4. **Heal partisi**: setelah disembuhkan, replikasi berikutnya (atau write
   baru) akan menyamakan data berdasarkan `version` tertinggi — namun data
   yang sempat divergen di mode AP tidak otomatis "digabung" tanpa
   write/replikasi baru, mencerminkan tantangan **konsistensi eventual**
   pada sistem nyata (mis. perlunya conflict resolution / anti-entropy).

## Pemetaan ke Sistem Nyata

| Mode dalam simulasi | Contoh sistem nyata |
|---|---|
| CP | ZooKeeper, etcd, HBase, MongoDB (default, dengan majority write concern) |
| AP | Cassandra, DynamoDB, CouchDB, Riak |

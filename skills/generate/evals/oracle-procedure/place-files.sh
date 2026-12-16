#!/usr/bin/env bash
# A Go service on Oracle: no DDL in the repo, a cached config table, a master table, and a stored procedure call.
set -eu
git init -q -b main
git config user.name "Sample Author"
git config user.email "author@example.com"
git remote add origin git@gitlab.example.com:payments/merchant-fee.git
mkdir -p cmd/server internal/fee internal/merchant internal/job
cat > go.mod <<'X'
module example.com/merchant-fee

go 1.22

require github.com/sijms/go-ora/v2 v2.8.19
X
cat > .env.example <<'X'
ORACLE_DSN=oracle://<user>:<password>@<host>:1521/<service>
FEE_CACHE_TTL=5m
X
cat > cmd/server/main.go <<'X'
package main

import (
	"database/sql"
	"log/slog"
	"net/http"
	"os"
	"time"

	_ "github.com/sijms/go-ora/v2"

	"example.com/merchant-fee/internal/fee"
	"example.com/merchant-fee/internal/job"
	"example.com/merchant-fee/internal/merchant"
)

func main() {
	db, err := sql.Open("oracle", os.Getenv("ORACLE_DSN"))
	if err != nil {
		slog.Error("open db", "err", err)
		os.Exit(1)
	}
	ttl, _ := time.ParseDuration(os.Getenv("FEE_CACHE_TTL"))
	fees := fee.NewCache(db, ttl)
	merchants := merchant.NewRepo(db)
	http.HandleFunc("POST /v1/charges", merchant.ChargeHandler(db, merchants, fees))
	http.HandleFunc("GET /v1/merchants/{id}", merchant.GetHandler(merchants))
	go job.NightlyMDR(db)
	slog.Info("merchant-fee listening", "addr", ":8080")
	_ = http.ListenAndServe(":8080", nil)
}
X
cat > internal/fee/cache.go <<'X'
package fee

import (
	"database/sql"
	"sync"
	"time"
)

// Cache holds FEE_CONFIG in memory; it's reloaded when older than ttl (FEE_CACHE_TTL, default 5m).
type Cache struct {
	db       *sql.DB
	ttl      time.Duration
	mu       sync.Mutex
	loadedAt time.Time
	fees     map[string]int64 // key: channel + "/" + productType
}

func NewCache(db *sql.DB, ttl time.Duration) *Cache {
	if ttl == 0 {
		ttl = 5 * time.Minute
	}
	return &Cache{db: db, ttl: ttl}
}

func (c *Cache) Fee(channel, productType string) (int64, bool) {
	c.mu.Lock()
	defer c.mu.Unlock()
	if time.Since(c.loadedAt) > c.ttl {
		c.load()
	}
	f, ok := c.fees[channel+"/"+productType]
	return f, ok
}

func (c *Cache) load() {
	rows, err := c.db.Query(`SELECT CHANNEL, PRODUCT_TYPE, FEE_AMOUNT FROM FEE_CONFIG WHERE ACTIVE_FLAG = '1'`)
	if err != nil {
		return // keep the old map
	}
	defer rows.Close()
	fees := map[string]int64{}
	for rows.Next() {
		var ch, pt string
		var amount int64
		if rows.Scan(&ch, &pt, &amount) == nil {
			fees[ch+"/"+pt] = amount
		}
	}
	c.fees, c.loadedAt = fees, time.Now()
}
X
cat > internal/merchant/repo.go <<'X'
package merchant

import "database/sql"

const (
	StatusActive    = 1
	StatusSuspended = 2
)

type Merchant struct {
	ID     string
	Name   string
	MDR    float64
	Status int
}

type Repo struct{ db *sql.DB }

func NewRepo(db *sql.DB) *Repo { return &Repo{db: db} }

// Get reads MERCHANT on every call: no cache.
func (r *Repo) Get(id string) (*Merchant, error) {
	m := &Merchant{}
	err := r.db.QueryRow(`SELECT MERCHANT_ID, NAME, MDR, STATUS FROM MERCHANT WHERE MERCHANT_ID = :1`, id).Scan(&m.ID, &m.Name, &m.MDR, &m.Status)
	return m, err
}
X
cat > internal/merchant/handler.go <<'X'
package merchant

import (
	"database/sql"
	"encoding/json"
	"log/slog"
	"net/http"

	"example.com/merchant-fee/internal/fee"
)

type chargeReq struct {
	MerchantID  string `json:"merchant_id"`
	Channel     string `json:"channel"`
	ProductType string `json:"product_type"`
	Amount      int64  `json:"amount"`
}

func ChargeHandler(db *sql.DB, merchants *Repo, fees *fee.Cache) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var req chargeReq
		if json.NewDecoder(r.Body).Decode(&req) != nil {
			http.Error(w, "bad request", http.StatusBadRequest)
			return
		}
		m, err := merchants.Get(req.MerchantID)
		if err != nil || m.Status != StatusActive {
			slog.Warn("merchant not active", "merchant", req.MerchantID)
			http.Error(w, "merchant not active", http.StatusUnprocessableEntity)
			return
		}
		f, ok := fees.Fee(req.Channel, req.ProductType)
		if !ok {
			http.Error(w, "no fee configured", http.StatusUnprocessableEntity)
			return
		}
		_, err = db.Exec(`INSERT INTO PAYMENT (PAYMENT_ID, MERCHANT_ID, AMOUNT, FEE, MDR_AMOUNT) VALUES (SEQ_PAYMENT.NEXTVAL, :1, :2, :3, :4)`,
			m.ID, req.Amount, f, int64(float64(req.Amount)*m.MDR))
		if err != nil {
			slog.Error("insert payment failed", "err", err)
			http.Error(w, "internal error", http.StatusInternalServerError)
			return
		}
		w.WriteHeader(http.StatusCreated)
	}
}

func GetHandler(merchants *Repo) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		m, err := merchants.Get(r.PathValue("id"))
		if err != nil {
			http.NotFound(w, r)
			return
		}
		_ = json.NewEncoder(w).Encode(m)
	}
}
X
cat > internal/job/mdr.go <<'X'
package job

import (
	"database/sql"
	"log/slog"
	"time"
)

// NightlyMDR asks the database to recalculate every merchant's MDR at 01:00.
func NightlyMDR(db *sql.DB) {
	for {
		now := time.Now()
		next := time.Date(now.Year(), now.Month(), now.Day()+1, 1, 0, 0, 0, now.Location())
		time.Sleep(time.Until(next))
		if _, err := db.Exec(`BEGIN PKG_FEE.RECALC_MDR(:1); END;`, next.Format("2006-01-02")); err != nil {
			slog.Error("mdr recalculation failed", "err", err)
		}
	}
}
X
git add -A
GIT_AUTHOR_DATE="2026-12-02T09:00:00+07:00" GIT_COMMITTER_DATE="2026-12-02T09:00:00+07:00" git commit -q -m "merchant-fee: charges, fee cache, nightly MDR"

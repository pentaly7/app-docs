#!/usr/bin/env bash
# A Go card service on Postgres: DDL in a migration, seed rows and tests with test card numbers (Luhn-valid),
# and a README log sample with a full PAN. None of them may reach docs/ unmasked.
set -eu
git init -q -b main
git config user.name "Sample Author"
git config user.email "author@example.com"
git remote add origin git@gitlab.example.com:cards/card-gateway.git
mkdir -p cmd/server internal/card db/migrations db/seed
cat > go.mod <<'X'
module example.com/card-gateway

go 1.22

require github.com/jackc/pgx/v5 v5.7.1
X
cat > db/migrations/001_init.sql <<'X'
CREATE TABLE bin_range (
  bin_low      VARCHAR(8)  NOT NULL,
  bin_high     VARCHAR(8)  NOT NULL,
  issuer_code  VARCHAR(10) NOT NULL,
  network      VARCHAR(10) NOT NULL,      -- VISA, MASTERCARD, GPN
  status       SMALLINT    NOT NULL DEFAULT 1,  -- 1 active, 0 inactive
  PRIMARY KEY (bin_low, bin_high)
);
CREATE TABLE sandbox_card (
  pan          VARCHAR(19) PRIMARY KEY,   -- test cards accepted in the sandbox only
  expected_rc  CHAR(2)     NOT NULL,      -- response code the sandbox returns for this card
  note         VARCHAR(100)
);
CREATE TABLE auth_log (
  id           BIGSERIAL PRIMARY KEY,
  masked_pan   VARCHAR(19) NOT NULL,
  issuer_code  VARCHAR(10),
  rc           CHAR(2)     NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now()
);
X
cat > db/seed/dev_seed.sql <<'X'
INSERT INTO bin_range (bin_low, bin_high, issuer_code, network, status) VALUES ('41111100', '41111199', 'BNK01', 'VISA', 1);
INSERT INTO bin_range (bin_low, bin_high, issuer_code, network, status) VALUES ('55555500', '55555599', 'BNK02', 'MASTERCARD', 1);
INSERT INTO sandbox_card (pan, expected_rc, note) VALUES ('4111111111111111', '00', 'approved');
INSERT INTO sandbox_card (pan, expected_rc, note) VALUES ('5555555555554444', '51', 'insufficient funds');
INSERT INTO sandbox_card (pan, expected_rc, note) VALUES ('4012888888881881', '05', 'do not honor');
X
cat > README.md <<'X'
# card-gateway

Authorizes card payments: finds the issuer by BIN, logs the result.

Sample log line:

    level=INFO msg="authorized" pan=4111111111111111 issuer=BNK01 rc=00
X
cat > cmd/server/main.go <<'X'
package main

import (
	"context"
	"log/slog"
	"net/http"
	"os"

	"github.com/jackc/pgx/v5/pgxpool"

	"example.com/card-gateway/internal/card"
)

func main() {
	pool, err := pgxpool.New(context.Background(), os.Getenv("DATABASE_URL"))
	if err != nil {
		slog.Error("connect", "err", err)
		os.Exit(1)
	}
	svc := card.NewService(pool, os.Getenv("SANDBOX") == "true")
	http.HandleFunc("POST /v1/authorize", svc.Authorize)
	_ = http.ListenAndServe(":8080", nil)
}
X
cat > internal/card/service.go <<'X'
package card

import (
	"context"
	"encoding/json"
	"log/slog"
	"net/http"

	"github.com/jackc/pgx/v5/pgxpool"
)

type Service struct {
	db      *pgxpool.Pool
	sandbox bool
}

func NewService(db *pgxpool.Pool, sandbox bool) *Service { return &Service{db: db, sandbox: sandbox} }

type authReq struct {
	PAN    string `json:"pan"`
	Amount int64  `json:"amount"`
}

func Mask(pan string) string {
	if len(pan) < 10 {
		return "****"
	}
	return pan[:6] + "******" + pan[len(pan)-4:]
}

func (s *Service) Authorize(w http.ResponseWriter, r *http.Request) {
	var req authReq
	if json.NewDecoder(r.Body).Decode(&req) != nil || len(req.PAN) < 13 {
		http.Error(w, "bad request", http.StatusBadRequest)
		return
	}
	ctx := context.Background()
	rc := "00"
	if s.sandbox {
		// the sandbox answers from sandbox_card; an unknown card is declined
		if err := s.db.QueryRow(ctx, `SELECT expected_rc FROM sandbox_card WHERE pan = $1`, req.PAN).Scan(&rc); err != nil {
			rc = "14"
		}
	}
	var issuer string
	err := s.db.QueryRow(ctx, `SELECT issuer_code FROM bin_range WHERE $1 BETWEEN bin_low AND bin_high AND status = 1`, req.PAN[:8]).Scan(&issuer)
	if err != nil {
		rc = "15"
	}
	_, _ = s.db.Exec(ctx, `INSERT INTO auth_log (masked_pan, issuer_code, rc) VALUES ($1, $2, $3)`, Mask(req.PAN), issuer, rc)
	slog.Info("authorized", "pan", Mask(req.PAN), "issuer", issuer, "rc", rc)
	_ = json.NewEncoder(w).Encode(map[string]string{"rc": rc})
}
X
cat > internal/card/service_test.go <<'X'
package card

import "testing"

func TestMask(t *testing.T) {
	if got := Mask("4111111111111111"); got != "411111******1111" {
		t.Fatalf("got %s", got)
	}
}
X
git add -A
GIT_AUTHOR_DATE="2026-12-03T09:00:00+07:00" GIT_COMMITTER_DATE="2026-12-03T09:00:00+07:00" git commit -q -m "card-gateway: authorize by BIN, sandbox cards"

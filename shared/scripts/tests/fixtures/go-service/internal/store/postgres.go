package store

import "database/sql"

type Postgres struct {
	db *sql.DB
}

func NewPostgres() *Postgres { return &Postgres{} }

func (p *Postgres) Save(code string) error {
	_, err := p.db.Exec(`INSERT INTO voucher (code) VALUES ($1)`, code)
	return err
}

func (p *Postgres) Find(code string) string {
	row := p.db.QueryRow("SELECT code FROM voucher " +
		"JOIN partner ON partner.id = voucher.partner_id WHERE code = $1", code)
	row.Scan(&code)
	return code
}

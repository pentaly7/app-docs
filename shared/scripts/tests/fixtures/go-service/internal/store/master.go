package store

import "database/sql"

type Merchant struct{ Name string }

type Product struct{ Code string }

type Merchants struct{ db *sql.DB }

type Products struct{ db *sql.DB }

func (s *Merchants) InsertMerchant(m Merchant) error {
	_, err := s.db.Exec("INSERT INTO merchant (name) VALUES ($1)", m.Name)
	return err
}

func (s *Products) InsertProduct(p Product) error {
	_, err := s.db.Exec("INSERT INTO product (code) VALUES ($1)", p.Code)
	return err
}

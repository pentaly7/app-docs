package service

type Store interface {
	Save(code string) error
	Find(code string) string
}

type Vouchers struct {
	store Store
}

func New(s Store) *Vouchers { return &Vouchers{store: s} }

func (v *Vouchers) Create(code string) error {
	return v.store.Save(code)
}

func (v *Vouchers) Find(code string) string {
	return v.store.Find(code)
}

func (v *Vouchers) Expire() {
	v.store.Save("expired")
}

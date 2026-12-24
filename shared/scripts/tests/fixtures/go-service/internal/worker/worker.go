package worker

import "example.com/voucher/internal/service"

const Redeem = "0200"

type Worker struct {
	vouchers *service.Vouchers
	handlers map[string]func(string)
}

func New(v *service.Vouchers) *Worker {
	w := &Worker{vouchers: v}
	w.handlers = map[string]func(string){
		"create": w.create,
		"expire": func(string) {
			v.Expire()
		},
	}
	return w
}

func (w *Worker) Run() {
	for {
		w.dispatch("0200", "x")
	}
}

func (w *Worker) dispatch(kind, code string) {
	switch kind {
	case Redeem, "0220":
		w.create(code)
	case "0400":
		w.vouchers.Expire()
	default:
		w.handlers[kind](code)
	}
}

func (w *Worker) create(code string) {
	w.vouchers.Create(code)
}

package main

import (
	"net/http"
	"time"

	"example.com/voucher/internal/handler"
	"example.com/voucher/internal/service"
	"example.com/voucher/internal/store"
	"example.com/voucher/internal/worker"
	"github.com/gin-gonic/gin"
	"github.com/go-chi/chi/v5"
	"github.com/robfig/cron/v3"
)

func main() {
	vouchers := service.New(store.NewPostgres())
	h := handler.NewVoucher(vouchers)

	r := gin.New()
	v1 := r.Group("/v1")
	orders := v1.Group("/vouchers")
	orders.POST("", auth, h.Create)
	orders.GET("/:code", h.Get)
	master := handler.NewMaster(&store.Merchants{}, &store.Products{})
	v1.POST("/merchants", master.CreateMerchant)
	v1.POST("/products", master.CreateProduct)
	v1.POST("/notify", master.Notify)
	r.GET("/health", func(c *gin.Context) {
		c.String(200, "ok")
	})

	admin := chi.NewRouter()
	admin.Route("/admin", func(r chi.Router) {
		r.Post("/reload", h.Reload)
	})
	http.HandleFunc("GET /version", version)
	http.HandleFunc("GET /count", count(vouchers))

	jobs := cron.New()
	jobs.AddFunc("@daily", vouchers.Expire)

	w := worker.New(vouchers)
	go w.Run()
	go func() {
		for {
			vouchers.Expire()
			time.Sleep(time.Minute)
		}
	}()
	r.Run()
}

func auth(c *gin.Context) {}

func count(vouchers *service.Vouchers) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		w.Write([]byte(vouchers.Find(r.URL.Query().Get("code"))))
	}
}

func version(w http.ResponseWriter, r *http.Request) {
	w.Write([]byte("1"))
	w.Header()
}

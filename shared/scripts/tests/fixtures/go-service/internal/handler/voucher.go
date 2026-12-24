package handler

import (
	"example.com/voucher/internal/service"
	"github.com/gin-gonic/gin"
)

type Voucher struct {
	vouchers *service.Vouchers
}

func NewVoucher(v *service.Vouchers) *Voucher { return &Voucher{vouchers: v} }

func (h *Voucher) Create(c *gin.Context) {
	if err := h.vouchers.Create(c.Query("code")); err != nil {
		c.Status(400)
	}
}

func (h *Voucher) Get(c *gin.Context) {
	c.JSON(200, h.vouchers.Find(c.Param("code")))
}

func (h *Voucher) Reload(w any, r any) {
	h.vouchers.Expire()
}

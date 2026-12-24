package handler

import (
	"net/http"

	"example.com/voucher/internal/store"
	"github.com/gin-gonic/gin"
)

type Master struct {
	merchants *store.Merchants
	products  *store.Products
}

func NewMaster(m *store.Merchants, p *store.Products) *Master { return &Master{merchants: m, products: p} }

func (h *Master) CreateMerchant(c *gin.Context) {
	var merchant store.Merchant
	if err := c.ShouldBindJSON(&merchant); err != nil {
		c.Status(400)
		return
	}
	h.merchants.InsertMerchant(merchant)
	c.JSON(201, merchant)
}

func (h *Master) CreateProduct(c *gin.Context) {
	var product store.Product
	if err := c.ShouldBindJSON(&product); err != nil {
		c.Status(400)
		return
	}
	h.products.InsertProduct(product)
	c.JSON(201, product)
}

func (h *Master) Notify(c *gin.Context) {
	response, err := http.Get("https://partner.example.com/ping")
	if err != nil {
		c.Status(502)
		return
	}
	response.Body.Close()
	c.Status(204)
}

from pydantic import BaseModel, field_validator,model_validator,computed_field


class Order(BaseModel):
    order_id: str
    customer_id: str
    price: float
    qty: int

    @field_validator("price")
    @classmethod
    def price_positive(cls,v:float) -> float:
        if v <= 0:
            raise ValueError("价格必须大于0")
        return v

    @model_validator(mode="after")
    def check(self) -> "Order":
        if self.qty <= 0:
            raise ValueError("数量必须大于0")
        return self

    @computed_field
    @property
    def total_price(self) -> float:
        return self.price * self.qty

"""A small shop bot with four deliberate bugs. Try: botwalk examples.broken_shop:dp"""

from aiogram import Dispatcher, F
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

dp = Dispatcher()
PRICES = {"tea": 300, "coffee": 500}


class Order(StatesGroup):
    address = State()


def keyboard(*buttons: tuple[str, str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=d)] for t, d in buttons]
    )


@dp.message(CommandStart())
async def start(message: Message) -> None:
    menu = keyboard(("Catalog", "catalog"), ("Delivery", "delivery"), ("Support", "support"))
    await message.answer("Welcome!", reply_markup=menu)  # bug 1: nothing handles "support"


@dp.callback_query(F.data == "catalog")
async def catalog(query: CallbackQuery) -> None:
    await query.answer()
    items = keyboard(("Tea", "item:tea"), ("Coffee", "item:coffee"), ("Cocoa", "item:cocoa"))
    await query.message.edit_text("Catalog", reply_markup=items)


@dp.callback_query(F.data.startswith("item:"))
async def item(query: CallbackQuery) -> None:
    await query.answer()
    name = query.data.split(":")[1]
    price = PRICES[name]  # bug 2: cocoa has no price
    await query.message.edit_text(f"{name}: {price}", reply_markup=keyboard(("Buy", f"buy:{name}")))


@dp.callback_query(F.data == "delivery")
async def delivery(query: CallbackQuery) -> None:
    await query.message.answer("We deliver every day")  # bug 3: no query.answer()


@dp.callback_query(F.data.startswith("buy:"))
async def buy(query: CallbackQuery, state: FSMContext) -> None:
    await query.answer()
    await state.set_state(Order.address)
    await query.message.answer("Where should we deliver?")


@dp.message(Order.address)
async def address(message: Message, state: FSMContext) -> None:
    await state.clear()
    text = f"Order accepted: <b>{message.text}"  # bug 4: the tag is never closed
    await message.answer(text, parse_mode="HTML")

"""AsyncOrderGateway — Phase 2 async order path with Fyers order socket.

Replaces the synchronous place_order() call in the execution hot path.

Architecture:
  submit_signal(signal)            → async, fire-and-forget
      └─ risk check (in-memory)
      └─ order_manager.place_order_async() → asyncio.to_thread(REST)
      └─ FyersOrderSocket callback updates OrderManager + PositionManager

  FyersOrderSocket (background thread):
      on_orders   → OrderManager.apply_order_update()
      on_trades   → PositionManager.apply_trade_update()
      on_positions → PositionManager.apply_position_update()

Connection lifecycle:
  await gateway.connect()     → start socket in daemon thread
  await gateway.disconnect()  → close socket cleanly
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from src.telemetry.latency_tracker import ORDER_REST, SIGNAL_TO_ORDER
from src.utils.logger import get_logger

logger = get_logger(__name__)


class AsyncOrderGateway:
    """Async gateway for order submission + real-time fill/ACK via Fyers order socket.

    Parameters
    ----------
    fyers_client:    FyersClient — provides access_token and place_order().
    order_manager:   OrderManager — state machine for open orders.
    position_manager: PositionManager — updated as a read model from socket events.
    risk_manager:    RiskManager — in-memory risk validation (no I/O).
    config:          AgentConfig — capital/risk limits.
    paper_mode:      If True, use order_manager paper path; skip socket.
    """

    def __init__(
        self,
        fyers_client: Any,
        order_manager: Any,
        position_manager: Any,
        risk_manager: Any,
        config: Any,
        paper_mode: bool = True,
    ) -> None:
        self._client = fyers_client
        self._order_manager = order_manager
        self._position_manager = position_manager
        self._risk = risk_manager
        self._config = config
        self._paper_mode = paper_mode
        self._socket: Any = None
        self._connected = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Start Fyers order socket in a daemon thread.

        Paper mode: no socket needed — order_manager simulates fills.
        Live mode: connects to wss://socket.fyers.in/trade/v3, subscribes to
        OnOrders + OnTrades + OnPositions.
        """
        if self._paper_mode:
            logger.info("order_gateway_paper_mode_no_socket")
            self._connected = True
            return

        access_token = getattr(self._client, "access_token", None)
        if not access_token:
            logger.warning("order_gateway_no_access_token_skip_socket")
            return

        try:
            from fyers_apiv3.FyersWebsocket.order_ws import FyersOrderSocket

            self._socket = FyersOrderSocket(
                access_token=access_token,
                write_to_file=False,
                log_path=None,
                on_orders=self._on_order_update,
                on_trades=self._on_trade_update,
                on_positions=self._on_position_update,
                on_error=self._on_socket_error,
                on_connect=self._on_socket_open,
                on_close=self._on_socket_close,
                reconnect=True,
                reconnect_retry=10,
            )
            # connect() is blocking (starts a daemon thread internally)
            await asyncio.to_thread(self._socket.connect)
            # subscribe to order + trade + position streams
            await asyncio.sleep(0.5)  # brief wait for connection to stabilise
            await asyncio.to_thread(self._socket.subscribe, "OnOrders,OnTrades,OnPositions")
            self._connected = True
            logger.info("order_gateway_socket_connected")
        except ImportError:
            logger.warning("fyers_order_socket_not_available_falling_back_to_rest")
            self._connected = True  # REST fallback still works
        except Exception as exc:
            logger.error("order_gateway_connect_failed", error=str(exc))
            self._connected = True  # allow REST fallback

    async def disconnect(self) -> None:
        """Close the order socket cleanly."""
        if self._socket is not None:
            try:
                await asyncio.to_thread(self._socket.close_connection)
            except Exception as exc:
                logger.debug("order_gateway_disconnect_error", error=str(exc))
            self._socket = None
        self._connected = False
        logger.info("order_gateway_disconnected")

    @property
    def is_connected(self) -> bool:
        return self._connected

    # ------------------------------------------------------------------
    # Hot path — called from SymbolActor._process_signals()
    # ------------------------------------------------------------------

    async def submit_signal(self, signal: Any) -> None:
        """Risk-check a signal and submit an order asynchronously.

        Uses place_order_async() which wraps REST in asyncio.to_thread.
        Phase 3: replace with direct Fyers order socket submit.
        """
        from src.execution.order_manager import Order, OrderSide, OrderType, ProductType

        t0 = time.monotonic_ns()

        # In-memory risk check
        ok = True
        reason = ""
        try:
            result = self._risk.validate_trade(
                symbol=signal.symbol,
                side=signal.signal_type.value,
                price=float(signal.price or 0),
                quantity=1,
                stop_loss=signal.stop_loss,
            )
            if isinstance(result, tuple):
                ok, reason = result
            else:
                ok = bool(result)
        except Exception as exc:  # noqa: BLE001
            logger.debug("risk_check_error_allowing", error=str(exc))

        if not ok:
            logger.info("signal_rejected_risk", symbol=signal.symbol, reason=reason)
            return

        side = OrderSide.BUY if signal.signal_type.value == "BUY" else OrderSide.SELL
        order = Order(
            symbol=signal.symbol,
            side=side,
            quantity=1,
            order_type=OrderType.MARKET,
            product_type=ProductType.INTRADAY,
            stop_loss=signal.stop_loss,
            target=signal.target,
            metadata={
                "strategy": signal.strategy_name,
                "signal_strength": getattr(signal.strength, "value", str(signal.strength)),
                "gateway": "async",
            },
        )

        t1 = time.monotonic_ns()
        try:
            result = await self._order_manager.place_order_async(order)
            elapsed_ms = (time.monotonic_ns() - t1) / 1_000_000
            ORDER_REST.record(t1)
            SIGNAL_TO_ORDER.record(t0)
            logger.info(
                "order_submitted_async",
                symbol=signal.symbol,
                side=side.value,
                elapsed_ms=round(elapsed_ms, 1),
                success=result.success,
                order_id=result.order_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("order_submit_failed", symbol=signal.symbol, error=str(exc))

    # ------------------------------------------------------------------
    # Fyers socket callbacks — called from socket background thread
    # ------------------------------------------------------------------

    def _on_order_update(self, msg: dict) -> None:
        """Receives parsed order ACK/fill from socket. Updates OrderManager state."""
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.call_soon_threadsafe(self._apply_order_update, msg)
        except RuntimeError:
            pass

    def _on_trade_update(self, msg: dict) -> None:
        """Receives fill confirmation (trade event). Updates PositionManager."""
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.call_soon_threadsafe(self._apply_trade_update, msg)
        except RuntimeError:
            pass

    def _on_position_update(self, msg: dict) -> None:
        """Receives live position update. Updates PositionManager as read model."""
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.call_soon_threadsafe(self._apply_position_update, msg)
        except RuntimeError:
            pass

    def _on_socket_error(self, error: Any) -> None:
        logger.error("order_socket_error", error=str(error))

    def _on_socket_open(self) -> None:
        logger.info("order_socket_opened")

    def _on_socket_close(self, msg: dict) -> None:
        logger.info("order_socket_closed", msg=str(msg))
        self._connected = False

    # ------------------------------------------------------------------
    # Apply socket updates on the event loop thread (safe)
    # ------------------------------------------------------------------

    def _apply_order_update(self, msg: dict) -> None:
        try:
            self._order_manager.apply_socket_update(msg)
        except AttributeError:
            pass  # method added below; graceful if not yet present
        except Exception as exc:
            logger.debug("apply_order_update_error", error=str(exc))

    def _apply_trade_update(self, msg: dict) -> None:
        try:
            self._position_manager.apply_trade_update(msg)
        except AttributeError:
            pass
        except Exception as exc:
            logger.debug("apply_trade_update_error", error=str(exc))

    def _apply_position_update(self, msg: dict) -> None:
        try:
            self._position_manager.apply_position_update(msg)
        except AttributeError:
            pass
        except Exception as exc:
            logger.debug("apply_position_update_error", error=str(exc))

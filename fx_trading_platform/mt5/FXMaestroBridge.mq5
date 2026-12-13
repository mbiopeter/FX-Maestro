// Read-only, single-chart publisher. No orders, DLLs or account credentials.
#property strict
#property version "1.00"
input string StreamToken = "";
input ushort StreamPort = 18754;
input int WatchLimit = 64;

int channel = INVALID_HANDLE;
long sequence = 0, login = 0;
string session, server;
ulong retry_at = 0, heartbeat_at = 0;
int delay_ms = 500;
MqlTick previous[];
string names[];

void Disconnect()
{
   if(channel != INVALID_HANDLE) SocketClose(channel);
   channel = INVALID_HANDLE;
   retry_at = GetTickCount64() + delay_ms;
   delay_ms = MathMin(15000, delay_ms * 2);
}

bool WriteLine(string line)
{
   if(channel == INVALID_HANDLE) return false;
   uchar bytes[];
   int size = StringToCharArray(line + "\n", bytes, 0, WHOLE_ARRAY, CP_UTF8) - 1;
   if(size <= 0 || !SocketIsWritable(channel) || SocketSend(channel, bytes, size) != size)
   {
      Disconnect();
      return false;
   }
   return true;
}

bool Publish(string body)
{
   ++sequence;
   if(login != AccountInfoInteger(ACCOUNT_LOGIN) || server != AccountInfoString(ACCOUNT_SERVER))
   {
      Disconnect();
      return false;
   }
   return WriteLine((string)sequence + "|" + (string)(long)TimeGMT() + "|" + body);
}

void Connect()
{
   if(GetTickCount64() < retry_at || !TerminalInfoInteger(TERMINAL_CONNECTED)) return;
   channel = SocketCreate();
   if(channel == INVALID_HANDLE || !SocketConnect(channel, "127.0.0.1", StreamPort, 250)
      || !SocketTimeouts(channel, 100, 100))
   {
      Disconnect();
      return;
   }
   login = AccountInfoInteger(ACCOUNT_LOGIN);
   server = AccountInfoString(ACCOUNT_SERVER);
   if(!WriteLine("FX1|" + StreamToken + "|" + (string)login + "|" + server + "|" + session)) return;
   heartbeat_at = 0;
   for(int i=0; i<ArraySize(names); ++i) names[i] = "";
}

void Quote(string symbol, int slot)
{
   MqlTick tick;
   if(symbol == "" || !SymbolInfoTick(symbol, tick) || tick.bid <= 0 || tick.ask < tick.bid) return;
   if(names[slot] == symbol && previous[slot].time_msc == tick.time_msc &&
      previous[slot].bid == tick.bid && previous[slot].ask == tick.ask) return;
   names[slot] = symbol;
   previous[slot] = tick;
   long age = (long)TimeTradeServer() - (long)tick.time;
   Publish("Q|" + symbol + "|" + (string)tick.time_msc + "|" +
           DoubleToString(tick.bid, 10) + "|" + DoubleToString(tick.ask, 10) + "|" + (string)age);
}

int OnInit()
{
   if(StringLen(StreamToken) < 24 || StringFind(StreamToken, "|") >= 0 ||
      WatchLimit < 1 || WatchLimit > 512) return INIT_PARAMETERS_INCORRECT;
   session = (string)(long)TimeGMT() + "-" + (string)GetMicrosecondCount() + "-" + (string)GetTickCount64();
   ArrayResize(previous, WatchLimit + 1);
   ArrayResize(names, WatchLimit + 1);
   return EventSetMillisecondTimer(100) ? INIT_SUCCEEDED : INIT_FAILED;
}

void OnTick()
{
   if(channel != INVALID_HANDLE) Quote(_Symbol, WatchLimit);
}

void OnTimer()
{
   if(channel != INVALID_HANDLE && (!TerminalInfoInteger(TERMINAL_CONNECTED) || !SocketIsConnected(channel)))
      Disconnect();
   if(channel == INVALID_HANDLE) Connect();
   if(channel == INVALID_HANDLE) return;
   if(GetTickCount64() >= heartbeat_at)
   {
      if(!Publish("H")) return;
      heartbeat_at = GetTickCount64() + 2000;
      delay_ms = 500;
   }
   int count = MathMin(SymbolsTotal(true), WatchLimit);
   for(int i=0; i<count && channel != INVALID_HANDLE; ++i)
   {
      string symbol = SymbolName(i, true);
      if(symbol != _Symbol) Quote(symbol, i);
   }
}

void OnTradeTransaction(const MqlTradeTransaction &trans,
                        const MqlTradeRequest &request, const MqlTradeResult &result)
{
   Publish("T|" + trans.symbol + "|" + (string)(int)trans.type + "|" +
           (string)trans.order + "|" + (string)trans.deal);
}

void OnDeinit(const int reason)
{
   EventKillTimer();
   Disconnect();
}

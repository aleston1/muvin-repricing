# Un solo worker: el hilo MQTT tiene que existir una única vez (si no, cada
# mensaje se procesaría dos veces). Los threads alcanzan para el tráfico web.
workers = 1
threads = 8
timeout = 60

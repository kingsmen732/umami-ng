docker create cmd , run in root dir
```
docker build -t analytics-backend ./backend
```

docker run cmd 
```
docker run -d \
  --name analytics-backend \
  -p 5000:5000 \
  --env-file backend/.env \
  analytics-backend
```

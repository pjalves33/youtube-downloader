FROM python:3.11-slim

# Instala Node.js (necessário para pytubefix)
RUN apt-get update && \
    apt-get install -y nodejs npm && \
    rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copia requirements e instala dependências
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copia o código da aplicação
COPY app.py .
COPY templates/ templates/

# Cria pasta temporária para downloads
RUN mkdir -p /tmp/downloads

# Expõe a porta
EXPOSE 5001

# Comando para rodar a aplicação
CMD ["python", "app.py"]

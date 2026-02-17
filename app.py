from flask import Flask, render_template, request, jsonify, send_file
from pytubefix import YouTube
from pytubefix.cli import on_progress
import os
import shutil
from threading import Thread
import time

app = Flask(__name__)

# Pasta temporária para downloads
TEMP_FOLDER = '/tmp/downloads'
os.makedirs(TEMP_FOLDER, exist_ok=True)

# Mapeamento das pastas do Jellyfin
JELLYFIN_FOLDERS = {
    'filmes': '/media/filmes',
    'filmes_infantis': '/media/filmes_infantis',
    'series': '/media/series'
}

# Dicionário para armazenar status dos downloads
downloads_status = {}

def atualizar_progresso_custom(stream, chunk, bytes_remaining, download_id):
    """Callback personalizado para atualizar progresso"""
    total_size = stream.filesize
    bytes_downloaded = total_size - bytes_remaining
    percentage = (bytes_downloaded / total_size) * 100
    
    downloads_status[download_id]['progress'] = f"{percentage:.1f}%"
    downloads_status[download_id]['bytes_downloaded'] = bytes_downloaded
    downloads_status[download_id]['total_size'] = total_size

def tentar_clients(url, funcao_callback):
    """
    Tenta diferentes clients até conseguir conectar
    Retorna (yt_object, client_name) ou (None, None)
    """
    clients = ['ANDROID', 'IOS', 'ANDROID_EMBED', 'ANDROID_MUSIC']
    
    for client in clients:
        try:
            yt = YouTube(url, client, on_progress_callback=funcao_callback)
            # Testa se consegue acessar o título (valida conexão)
            _ = yt.title
            return yt, client
        except Exception as e:
            continue
    
    return None, None

def baixar_video(url, download_id, opcao='video', resolucao=None, jellyfin_folder='filmes'):
    """Função que faz o download do vídeo"""
    
    try:
        downloads_status[download_id] = {
            'status': 'connecting',
            'progress': '0%',
            'titulo': '',
            'arquivo': '',
            'opcao': opcao,
            'jellyfin_folder': jellyfin_folder
        }
        
        # Tenta conectar com diferentes clients
        yt, client_usado = tentar_clients(
            url, 
            lambda s, c, br: atualizar_progresso_custom(s, c, br, download_id)
        )
        
        if not yt:
            raise Exception("Não foi possível conectar ao vídeo com nenhum client")
        
        downloads_status[download_id]['client'] = client_usado
        downloads_status[download_id]['status'] = 'downloading'
        
        titulo = yt.title
        downloads_status[download_id]['titulo'] = titulo
        downloads_status[download_id]['autor'] = yt.author
        downloads_status[download_id]['duracao'] = f"{yt.length // 60}:{yt.length % 60:02d}"
        
        # Escolhe a stream baseado na opção
        if opcao == 'audio':
            stream = yt.streams.get_audio_only()
            if not stream:
                raise Exception("Stream de áudio não disponível")
            downloads_status[download_id]['tipo'] = 'Áudio'
            
        elif opcao == 'resolucao_especifica' and resolucao:
            stream = yt.streams.filter(progressive=True, resolution=resolucao).first()
            if not stream:
                stream = yt.streams.get_highest_resolution()
            downloads_status[download_id]['tipo'] = f'Vídeo {stream.resolution}'
            
        else:  # video (melhor qualidade)
            stream = yt.streams.get_highest_resolution()
            if not stream:
                raise Exception("Nenhuma stream de vídeo disponível")
            downloads_status[download_id]['tipo'] = f'Vídeo {stream.resolution}'
        
        downloads_status[download_id]['resolucao'] = stream.resolution if hasattr(stream, 'resolution') else 'N/A'
        downloads_status[download_id]['tamanho'] = f"{stream.filesize_mb:.2f} MB"
        
        # Faz o download para pasta temporária
        downloads_status[download_id]['status'] = 'downloading'
        output_file = stream.download(output_path=TEMP_FOLDER)
        
        # Se for áudio, renomeia para .mp3
        if opcao == 'audio':
            base, ext = os.path.splitext(output_file)
            new_file = base + '.mp3'
            if os.path.exists(new_file):
                os.remove(new_file)
            os.rename(output_file, new_file)
            output_file = new_file
        
        # Move para a pasta do Jellyfin
        downloads_status[download_id]['status'] = 'moving'
        jellyfin_path = JELLYFIN_FOLDERS.get(jellyfin_folder, JELLYFIN_FOLDERS['filmes'])
        
        # Cria a pasta de destino se não existir
        os.makedirs(jellyfin_path, exist_ok=True)
        
        # Move o arquivo
        filename = os.path.basename(output_file)
        destino = os.path.join(jellyfin_path, filename)
        
        # Se arquivo já existe, sobrescreve
        if os.path.exists(destino):
            os.remove(destino)
        
        shutil.move(output_file, destino)
        
        # Atualiza status final
        downloads_status[download_id]['status'] = 'completed'
        downloads_status[download_id]['progress'] = '100%'
        downloads_status[download_id]['arquivo'] = filename
        downloads_status[download_id]['caminho_completo'] = destino
        
    except Exception as e:
        downloads_status[download_id]['status'] = 'error'
        downloads_status[download_id]['error'] = str(e)

@app.route('/')
def index():
    """Página inicial"""
    return render_template('index.html')

@app.route('/info', methods=['POST'])
def obter_info():
    """Obtém informações do vídeo"""
    data = request.get_json()
    url = data.get('url')
    
    if not url:
        return jsonify({'error': 'URL não fornecida'}), 400
    
    try:
        # Tenta conectar com diferentes clients
        yt, client_usado = tentar_clients(url, None)
        
        if not yt:
            return jsonify({'error': 'Não foi possível conectar ao vídeo'}), 400
        
        # Lista resoluções disponíveis
        resolucoes = []
        streams_visto = set()
        
        for stream in yt.streams.filter(progressive=True).order_by('resolution').desc():
            if stream.resolution not in streams_visto:
                resolucoes.append({
                    'resolution': stream.resolution,
                    'size_mb': f"{stream.filesize_mb:.2f}",
                    'mime_type': stream.mime_type
                })
                streams_visto.add(stream.resolution)
        
        info = {
            'titulo': yt.title,
            'autor': yt.author,
            'duracao': f"{yt.length // 60}:{yt.length % 60:02d}",
            'views': f"{yt.views:,}",
            'thumbnail': yt.thumbnail_url,
            'resolucoes': resolucoes,
            'audio_disponivel': yt.streams.get_audio_only() is not None,
            'client_usado': client_usado
        }
        
        return jsonify(info)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/download', methods=['POST'])
def iniciar_download():
    """Inicia o download do vídeo"""
    data = request.get_json()
    url = data.get('url')
    opcao = data.get('opcao', 'video')
    resolucao = data.get('resolucao', None)
    jellyfin_folder = data.get('jellyfin_folder', 'filmes')
    
    if not url:
        return jsonify({'error': 'URL não fornecida'}), 400
    
    if jellyfin_folder not in JELLYFIN_FOLDERS:
        return jsonify({'error': 'Pasta do Jellyfin inválida'}), 400
    
    # Gera ID único para o download
    download_id = str(int(time.time() * 1000))
    
    # Inicia download em thread separada
    thread = Thread(target=baixar_video, args=(url, download_id, opcao, resolucao, jellyfin_folder))
    thread.daemon = True
    thread.start()
    
    return jsonify({
        'download_id': download_id,
        'message': 'Download iniciado!'
    })

@app.route('/status/<download_id>')
def obter_status(download_id):
    """Retorna o status do download"""
    status = downloads_status.get(download_id, {'status': 'not_found'})
    return jsonify(status)

@app.route('/jellyfin-folders')
def listar_pastas():
    """Lista as pastas disponíveis do Jellyfin"""
    folders = []
    for key, path in JELLYFIN_FOLDERS.items():
        folders.append({
            'id': key,
            'nome': key.replace('_', ' ').title(),
            'caminho': path,
            'existe': os.path.exists(path)
        })
    return jsonify(folders)

if __name__ == '__main__':
    print("=" * 70)
    print("🎥 YouTube Downloader Server")
    print("=" * 70)
    print(f"📁 Pasta temporária: {os.path.abspath(TEMP_FOLDER)}")
    print(f"📺 Pastas Jellyfin:")
    for nome, caminho in JELLYFIN_FOLDERS.items():
        status = "✓" if os.path.exists(caminho) else "✗"
        print(f"   {status} {nome}: {caminho}")
    print(f"🌐 Acesse: http://localhost:5001")
    print("=" * 70)
    app.run(host='0.0.0.0', port=5001, debug=True)

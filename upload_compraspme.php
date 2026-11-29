<?php
session_start();
require 'conexao.php'; // usa o mesmo $pdo do login.php

if (!isset($_SESSION['logado']) || $_SESSION['logado'] !== true) {
    header("Location: login.php");
    exit;
}

$cliente = (string)$_SESSION['usuario'];
$emailCliente = (string)$_SESSION['email'];
$nomeClienteTela = (string)($_SESSION['nome'] ?? $cliente);
$idiomaCliente = strtolower((string)($_SESSION['idioma'] ?? $_SESSION['lang'] ?? 'pt'));

if (!in_array($idiomaCliente, ['pt', 'en'], true)) {
    $idiomaCliente = 'pt';
}

$txt = [
    'pt' => [
        'html_lang' => 'pt-BR',
        'page_title' => 'Envio de Arquivos Compras PME - MUPE Consultoria',
        'titulo' => 'Envio de Arquivos Compras PME',
        'cliente_identificado' => 'Cliente identificado',
        'arquivo_pedidos' => 'Arquivo de Pedidos (.csv ou .xlsx)',
        'instrucoes_pedidos' => "O arquivo deve conter (com cabeçalho na primeira linha):<br>
            1) identificação do pedido na primeira coluna;<br>
            2) data do pedido no formato <strong>DD/MM/AAAA</strong> (ou <strong>DDMMAAAA</strong>) na segunda coluna;<br>
            3) identificação do sku/artigo/produto/item na terceira coluna;<br>
            4) código do fornecedor na quarta coluna;<br>
            5) data desejada no formato <strong>DDMMAAAA</strong> (ou <strong>DD/MM/AAAA</strong>) na quinta coluna;<br>
            6) quantidade desejada na sexta coluna (sem separador de milhar por vírgula).<br><br>
            Não inclua descrição confidencial do item nem valores monetários.",
        'arquivo_entregas' => 'Arquivo de Entregas (.csv ou .xlsx)',
        'instrucoes_entregas' => "O arquivo deve conter (com cabeçalho na primeira linha):<br>
            1) identificação do pedido na primeira coluna;<br>
            2) identificação do sku/artigo/produto/item na segunda coluna;<br>
            3) código do fornecedor na terceira coluna;<br>
            4) quantidade entregue na quarta coluna (sem separador de milhar por vírgula);<br>
            5) data da entrega no formato <strong>DDMMAAAA</strong> (ou <strong>DD/MM/AAAA</strong>) na quinta coluna.",
        'arquivo_leadtime' => 'Arquivo de Leadtime (.csv ou .xlsx)',
        'instrucoes_leadtime' => "O arquivo deve conter (com cabeçalho na primeira linha):<br>
            1) código do fornecedor na primeira coluna;<br>
            2) identificação do sku/artigo/produto/item na segunda coluna;<br>
            3) leadtime em dias na terceira coluna (somente o número, sem escrever “dias”).<br><br>
            Caso algum fornecedor/SKU não tenha leadtime válido cadastrado, o processamento será bloqueado e você receberá um alerta por e-mail.",
        'enviar_processar' => 'Enviar arquivos e iniciar processamento',
        'aguarde' => '⏳ Processando arquivos... por favor aguarde.',
        'sucesso1' => 'Arquivos enviados com sucesso!',
        'sucesso2' => 'O processamento foi iniciado automaticamente.',
        'sucesso3' => 'O resultado será enviado para o e‑mail cadastrado.',
        'voltar_site' => 'Voltar ao site MUPE Consultoria',
        'processamento_iniciado' => 'Processamento iniciado. Você receberá o resultado por e‑mail.',
        'alerta_leadtime' => 'Atenção: processamento bloqueado por leadtime faltante. Verifique seu e-mail para detalhes.',
        'erro_envio' => "Arquivo '%s' não enviado.",
        'erro_tipo' => "Erro: o arquivo '%s' deve ser .csv, .xlsx ou .xls",
        'falha_comunicacao' => "Falha de comunicação ao enviar '%s'",
        'resposta_invalida' => "Resposta inválida do servidor (HTTP %s) para '%s'.",
        'aviso_processamento' => 'Aviso na chamada de processamento: ',
        'label_pedidos' => 'Pedidos',
        'label_entregas' => 'Entregas',
        'label_leadtime' => 'Leadtime'
    ],
    'en' => [
        'html_lang' => 'en',
        'page_title' => 'Purchase Planning File Upload - MUPE Consulting',
        'titulo' => 'Purchase Planning File Upload',
        'cliente_identificado' => 'Logged-in customer',
        'arquivo_pedidos' => 'Purchase Orders File (.csv or .xlsx)',
        'instrucoes_pedidos' => "The file must include (with headers in the first row):<br>
            1) purchase order ID in the first column;<br>
            2) order date in <strong>MM/DD/YYYY</strong> or <strong>DD/MM/YYYY</strong> format in the second column;<br>
            3) SKU / part / item ID in the third column;<br>
            4) supplier code in the fourth column;<br>
            5) requested delivery date in <strong>MM/DD/YYYY</strong> or <strong>DD/MM/YYYY</strong> format in the fifth column;<br>
            6) requested quantity in the sixth column (no comma thousands separator).<br><br>
            Do not include confidential item descriptions or monetary values.",
        'arquivo_entregas' => 'Supplier Deliveries File (.csv or .xlsx)',
        'instrucoes_entregas' => "The file must include (with headers in the first row):<br>
            1) purchase order ID in the first column;<br>
            2) SKU / part / item ID in the second column;<br>
            3) supplier code in the third column;<br>
            4) delivered quantity in the fourth column (no comma thousands separator);<br>
            5) actual delivery date in <strong>MM/DD/YYYY</strong> or <strong>DD/MM/YYYY</strong> format in the fifth column.",
        'arquivo_leadtime' => 'Supplier Lead Time File (.csv or .xlsx)',
        'instrucoes_leadtime' => "The file must include (with headers in the first row):<br>
            1) supplier code in the first column;<br>
            2) SKU / part / item ID in the second column;<br>
            3) lead time in days in the third column (numbers only, without the word “days”).<br><br>
            If any supplier/SKU is missing a valid lead time, processing will be blocked and you will receive an email alert.",
        'enviar_processar' => 'Upload Files and Start Analysis',
        'aguarde' => '⏳ Processing files... please wait.',
        'sucesso1' => 'Files uploaded successfully!',
        'sucesso2' => 'Your analysis has started automatically.',
        'sucesso3' => 'Results will be sent to your registered email address.',
        'voltar_site' => 'Return to MUPE Consulting Website',
        'processamento_iniciado' => 'Processing has started. Results will be delivered by email.',
        'alerta_leadtime' => 'Processing blocked because one or more supplier lead times are missing. Please check your email for details.',
        'erro_envio' => "File '%s' was not uploaded.",
        'erro_tipo' => "Error: file '%s' must be .csv, .xlsx or .xls",
        'falha_comunicacao' => "Communication error while uploading '%s'",
        'resposta_invalida' => "Invalid server response (HTTP %s) for '%s'.",
        'aviso_processamento' => 'Processing request warning: ',
        'label_pedidos' => 'Purchase Orders',
        'label_entregas' => 'Deliveries',
        'label_leadtime' => 'Lead Time'
    ]
];

function t(string $chave, ...$args): string
{
    global $txt, $idiomaCliente;
    $template = $txt[$idiomaCliente][$chave] ?? $chave;
    return !empty($args) ? sprintf($template, ...$args) : $template;
}

$railway_base = "https://alonissos-compraspme-production.up.railway.app";

function enviarArquivoPME(string $campo, string $endpoint, string $railway_base, string $clientId): array
{
    if (!isset($_FILES[$campo]) || $_FILES[$campo]['error'] !== UPLOAD_ERR_OK) {
        return ['status' => 'erro', 'mensagem' => t('erro_envio', $campo)];
    }

    $arquivo = $_FILES[$campo];
    $ext = strtolower(pathinfo($arquivo['name'], PATHINFO_EXTENSION));

    if (!in_array($ext, ['csv', 'xlsx', 'xls'], true)) {
        return [
            'status' => 'erro',
            'mensagem' => t('erro_tipo', $campo)
        ];
    }

    $mime = function_exists('mime_content_type')
        ? (mime_content_type($arquivo['tmp_name']) ?: 'application/octet-stream')
        : 'application/octet-stream';

    $curl = curl_init();
    curl_setopt_array($curl, [
        CURLOPT_URL => "$railway_base/$endpoint",
        CURLOPT_POST => true,
        CURLOPT_POSTFIELDS => [
            "file" => curl_file_create($arquivo['tmp_name'], $mime, basename($arquivo['name'])),
            "client_id" => $clientId
        ],
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT => 60
    ]);

    $resposta = curl_exec($curl);
    $curlErr = curl_error($curl);
    $httpCode = curl_getinfo($curl, CURLINFO_HTTP_CODE);
    curl_close($curl);

    if ($resposta === false || $resposta === '') {
        $msg = t('falha_comunicacao', $campo);
        return [
            'status' => 'erro',
            'mensagem' => $msg . ($curlErr ? ": $curlErr" : "")
        ];
    }

    $decoded = json_decode($resposta, true);
    if (!is_array($decoded)) {
        return [
            'status' => 'erro',
            'mensagem' => t('resposta_invalida', $httpCode, $campo)
        ];
    }

    return $decoded;
}

$mensagens = [];
$processado = false;

if ($_SERVER['REQUEST_METHOD'] === 'POST') {

    $respPedidos = enviarArquivoPME("pedidos", "upload_pedidos", $railway_base, $cliente);
    $respEntregas = enviarArquivoPME("entregas", "upload_entregas", $railway_base, $cliente);
    $respLeadtime = enviarArquivoPME("leadtime", "upload_leadtime", $railway_base, $cliente);

    $okPedidos = (($respPedidos['status'] ?? '') === 'ok');
    $okEntregas = (($respEntregas['status'] ?? '') === 'ok');
    $okLeadtime = (($respLeadtime['status'] ?? '') === 'ok');

    $mensagens[] = t('label_pedidos') . ": " . ($respPedidos['mensagem'] ?? '');
    $mensagens[] = t('label_entregas') . ": " . ($respEntregas['mensagem'] ?? '');
    $mensagens[] = t('label_leadtime') . ": " . ($respLeadtime['mensagem'] ?? '');

    if ($okPedidos && $okEntregas && $okLeadtime) {

        $stmt = $pdo->prepare("INSERT INTO uploads (cliente_id, tipo_arquivo) VALUES (:cliente_id, 'compraspme')");
        $stmt->execute([':cliente_id' => $cliente]);

        $queryUrl = http_build_query([
            'email' => $emailCliente,
            'nome' => $nomeClienteTela,
            'client_id' => $cliente,
            'lang' => $idiomaCliente
        ]);

        $curl = curl_init();
        curl_setopt_array($curl, [
            CURLOPT_URL => "$railway_base/processar_compraspme?" . $queryUrl,
            CURLOPT_RETURNTRANSFER => true,
            CURLOPT_TIMEOUT => 120
        ]);

        $respProc = curl_exec($curl);
        $errProc = curl_error($curl);
        curl_close($curl);

        if ($respProc === false && $errProc) {
            $mensagens[] = t('aviso_processamento') . $errProc;
        } else {
            $decodedProc = json_decode((string)$respProc, true);
            if (is_array($decodedProc) && (($decodedProc['status'] ?? '') === 'blocked_missing_leadtime')) {
                $mensagens[] = t('alerta_leadtime');
            }
        }

        $mensagens[] = t('processamento_iniciado');
        $processado = true;
    }
}
?>
<!DOCTYPE html>
<html lang="<?= htmlspecialchars(t('html_lang')) ?>">
<head>
<meta charset="UTF-8">
<title><?= htmlspecialchars(t('page_title')) ?></title>

<style>
body {
    font-family: Arial, sans-serif;
    background: #f3f4f6;
    margin: 0;
    padding: 0;
}

.container {
    max-width: 700px;
    margin: 40px auto;
    background: #ffffff;
    padding: 30px;
    border-radius: 10px;
    box-shadow: 0 8px 20px rgba(0,0,0,0.08);
}

h2 {
    margin-top: 0;
    font-size: 24px;
    color: #1f2933;
    border-bottom: 1px solid #e5e7eb;
    padding-bottom: 8px;
}

h3 {
    margin-top: 25px;
    color: #374151;
}

label {
    font-weight: bold;
    margin-top: 15px;
    display: block;
}

input[type="file"] {
    margin-top: 5px;
}

button {
    width: 100%;
    padding: 12px;
    background: #2563eb;
    color: #ffffff;
    border: none;
    border-radius: 6px;
    font-size: 15px;
    cursor: pointer;
    margin-top: 20px;
}

button:hover {
    background: #1d4ed8;
}

.msg {
    background: #e0f2fe;
    padding: 10px;
    border-radius: 6px;
    margin-top: 15px;
    color: #0369a1;
    font-size: 14px;
}

.sucesso {
    background: #dcfce7;
    padding: 15px;
    border-radius: 6px;
    margin-top: 20px;
    color: #166534;
    font-size: 15px;
    border-left: 5px solid #16a34a;
}

.botao-voltar {
    display: inline-block;
    margin-top: 20px;
    padding: 12px 20px;
    background: #2563eb;
    color: white;
    border-radius: 6px;
    text-decoration: none;
    font-size: 15px;
}

.botao-voltar:hover {
    background: #1d4ed8;
}
</style>
</head>

<body>

<div class="container">

<h2><?= htmlspecialchars(t('titulo')) ?></h2>

<p><?= htmlspecialchars(t('cliente_identificado')) ?>: <strong><?= htmlspecialchars($nomeClienteTela) ?></strong></p>

<form method="post" enctype="multipart/form-data" onsubmit="mostrarAguarde()">

<h3><?= htmlspecialchars(t('arquivo_pedidos')) ?></h3>

<p style="font-size:14px; color:#374151; background:#f9fafb; padding:10px; border-left:4px solid #2563eb; border-radius:6px;">
    <?= t('instrucoes_pedidos') ?>
</p>

<input type="file" name="pedidos" accept=".csv,.xlsx,.xls" required>


<h3><?= htmlspecialchars(t('arquivo_entregas')) ?></h3>

<p style="font-size:14px; color:#374151; background:#f9fafb; padding:10px; border-left:4px solid #2563eb; border-radius:6px;">
    <?= t('instrucoes_entregas') ?>
</p>

<input type="file" name="entregas" accept=".csv,.xlsx,.xls" required>


<h3><?= htmlspecialchars(t('arquivo_leadtime')) ?></h3>

<p style="font-size:14px; color:#374151; background:#f9fafb; padding:10px; border-left:4px solid #2563eb; border-radius:6px;">
    <?= t('instrucoes_leadtime') ?>
</p>

<input type="file" name="leadtime" accept=".csv,.xlsx,.xls" required>

<button type="submit"><?= htmlspecialchars(t('enviar_processar')) ?></button>

<div id="aguarde" style="display:none; margin-top:15px;">
    <?= htmlspecialchars(t('aguarde')) ?>
</div>

</form>

<?php if (!empty($mensagens)): ?>
<div class="msg">
    <?php foreach ($mensagens as $m): ?>
        <p><?= htmlspecialchars($m) ?></p>
    <?php endforeach; ?>
</div>
<?php endif; ?>

<?php if ($processado): ?>
<div class="sucesso">
    <p><strong><?= htmlspecialchars(t('sucesso1')) ?></strong></p>
    <p><?= htmlspecialchars(t('sucesso2')) ?></p>
    <p><?= htmlspecialchars(t('sucesso3')) ?></p>
</div>

<a href="https://mupeconsult.com/" class="botao-voltar"><?= htmlspecialchars(t('voltar_site')) ?></a>
<?php endif; ?>

</div>

<script>
function mostrarAguarde() {
    document.getElementById("aguarde").style.display = "block";

    const botoes = document.querySelectorAll(
        'button[type="submit"], input[type="submit"]'
    );

    botoes.forEach(btn => {
        btn.disabled = true;
    });
}
</script>

</body>
</html>
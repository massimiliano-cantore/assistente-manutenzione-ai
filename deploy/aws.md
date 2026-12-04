# Deploy su AWS (ECS Express Mode): configurazione una tantum

**ECS Express Mode** esegue un container su Fargate e crea da solo load balancer, HTTPS, scaling e log:
basta l'immagine. (È il servizio che AWS indica al posto di App Runner, chiuso ai nuovi clienti dal 30/04/2026.)

GitHub Actions accede ad AWS con **OIDC**: nessuna chiave di accesso salvata su GitHub.

> **Costi.** Express Mode usa Fargate e un Application Load Balancer, che **non sono gratuiti** (indicativamente
> qualche decina di euro al mese se lasciati accesi). Imposta un **budget** (Billing → Budgets, es. 10 €)
> e, dopo la prova, **elimina i servizi** (vedi in fondo).

Esegui i comandi una volta sola nel **CloudShell** della console AWS (ha già `aws`). Se il repository è un altro, aggiorna
`REPO` e `REPO_ID`. Se il tuo account consente una sola regione (es. piano gratuito), usa quella in `REGIONE`.

```bash
REGIONE=eu-central-1       # Francoforte (Milano, eu-south-1, va prima attivata nell'account)
REPO=massimiliano-cantore/assistente-manutenzione-ai
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
aws configure set region $REGIONE
export AWS_PAGER=""         # niente visualizzatore a pagine: i comandi incollati non si bloccano
# GitHub presenta l'identità anche con gli ID numerici: owner@ID/repo@ID (dal repository: Settings -> General non li
# mostra; si leggono con  curl -s https://api.github.com/repos/$REPO | grep -E '"id"' | head -2  -> repo, poi owner)
REPO_ID=massimiliano-cantore@333771096/assistente-manutenzione-ai@1482359220

# 1. registri delle immagini
aws ecr create-repository --repository-name kyros-cmms
aws ecr create-repository --repository-name kyros-assistente

# 2. chiave del modello in Secrets Manager (non finisce mai nel codice né nei log)
SECRET_ARN=$(aws secretsmanager create-secret --name groq-api-key \
  --secret-string "LA_TUA_CHIAVE_GROQ" --query ARN --output text)

# 3. ruolo di esecuzione dei task (scarica le immagini, scrive i log, legge il secret)
cat > fiducia-ecs.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
aws iam create-role --role-name kyrosTaskExecutionRole --assume-role-policy-document file://fiducia-ecs.json
aws iam attach-role-policy --role-name kyrosTaskExecutionRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
aws iam put-role-policy --role-name kyrosTaskExecutionRole --policy-name leggi-secret --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"secretsmanager:GetSecretValue\",\"Resource\":\"$SECRET_ARN\"}]}"

# 4. ruolo infrastruttura di Express Mode (crea load balancer, target group, scaling)
cat > fiducia-infra.json <<'EOF'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
aws iam create-role --role-name kyrosExpressInfraRole --assume-role-policy-document file://fiducia-infra.json
aws iam attach-role-policy --role-name kyrosExpressInfraRole \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices

# 4b. ruoli di servizio che la console crea da sola al primo uso di ECS (servono anche al deploy automatico)
for s in ecs.amazonaws.com elasticloadbalancing.amazonaws.com ecs.application-autoscaling.amazonaws.com; do
  aws iam create-service-linked-role --aws-service-name $s >/dev/null 2>&1 || true
done

# 5. OIDC: GitHub Actions può assumere un ruolo, solo da questo repository
aws iam create-open-id-connect-provider --url https://token.actions.githubusercontent.com \
  --client-id-list sts.amazonaws.com
cat > fiducia-github.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow",
 "Principal":{"Federated":"arn:aws:iam::$ACCOUNT:oidc-provider/token.actions.githubusercontent.com"},
 "Action":"sts:AssumeRoleWithWebIdentity",
 "Condition":{"StringEquals":{"token.actions.githubusercontent.com:aud":"sts.amazonaws.com"},
              "StringLike":{"token.actions.githubusercontent.com:sub":["repo:$REPO_ID:*","repo:$REPO:*"]}}}]}
EOF
aws iam create-role --role-name github-deploy-kyros --assume-role-policy-document file://fiducia-github.json
aws iam attach-role-policy --role-name github-deploy-kyros \
  --policy-arn arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryPowerUser
aws iam put-role-policy --role-name github-deploy-kyros --policy-name deploy-express --policy-document "{
 \"Version\":\"2012-10-17\",\"Statement\":[
  {\"Effect\":\"Allow\",\"Resource\":\"*\",\"Action\":[\"ecs:CreateCluster\",\"ecs:RegisterTaskDefinition\",
   \"ecs:CreateExpressGatewayService\",\"ecs:UpdateExpressGatewayService\",\"ecs:DescribeExpressGatewayService\",
   \"ecs:DescribeClusters\",\"ecs:DescribeServices\",\"ecs:ListServiceDeployments\",
   \"ecs:DescribeServiceDeployments\",\"ecs:TagResource\",\"ecs:UntagResource\"]},
  {\"Effect\":\"Allow\",\"Action\":\"iam:PassRole\",\"Resource\":[
   \"arn:aws:iam::$ACCOUNT:role/kyrosTaskExecutionRole\",\"arn:aws:iam::$ACCOUNT:role/kyrosExpressInfraRole\"]}]}"

# valori da copiare su GitHub
echo "AWS_REGION=$REGIONE"
echo "AWS_ROLE_ARN=arn:aws:iam::$ACCOUNT:role/github-deploy-kyros"
echo "AWS_EXECUTION_ROLE_ARN=arn:aws:iam::$ACCOUNT:role/kyrosTaskExecutionRole"
echo "AWS_INFRA_ROLE_ARN=arn:aws:iam::$ACCOUNT:role/kyrosExpressInfraRole"
echo "AWS_GROQ_SECRET_ARN=$SECRET_ARN"
```

Su GitHub, nel repository: **Settings → Secrets and variables → Actions → Variables**, crea le cinque variabili
stampate qui sopra. Poi **Actions → Deploy su AWS (ECS Express Mode) → Run workflow**. Il riepilogo mostra l'URL.

Se il primo deploy fallisce con un errore sul ruolo (`Unable to assume...`), aspetta un minuto che i ruoli appena
creati si propaghino e rilancia. Se l'errore è `Not authorized to perform sts:AssumeRoleWithWebIdentity`, controlla in
CloudTrail l'identità presentata da GitHub (`userName` dell'evento `AssumeRoleWithWebIdentity`) e allinea la condizione
`sub` della regola di fiducia.

## Spegnere tutto dopo la prova

```bash
for s in kyros-assistente kyros-cmms; do
  ARN=$(aws ecs list-services --cluster default --query "serviceArns[?contains(@,'$s')]|[0]" --output text)
  aws ecs delete-express-gateway-service --service-arn "$ARN"
done
```

Le immagini in ECR e il secret costano pochi centesimi al mese; puoi lasciarli per rilanciare il deploy quando serve.

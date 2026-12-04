# Deploy su Azure Container Apps: configurazione una tantum

**Azure Container Apps** esegue container senza gestire server, con HTTPS incluso e **scala a zero**: a riposo non
ci sono repliche accese e il piano gratuito mensile copre normalmente una demo. Imposta comunque un **budget**
(Cost Management → Budgets, es. 10 €).

GitHub Actions accede ad Azure con **OIDC** (federated credential): nessuna password salvata su GitHub.

Esegui i comandi una volta sola nel **Cloud Shell** del portale Azure (Bash, ha già `az`).

```bash
RG=kyros-rg
LUOGO=italynorth                         # Milano
ACR=kyrosacr$RANDOM                      # nome unico, solo lettere minuscole e cifre
AMBIENTE=kyros-env
REPO=massimiliano-cantore@333771096/assistente-manutenzione-ai@1482359220   # formato con ID usato da GitHub per OIDC
SUB=$(az account show --query id -o tsv)
TENANT=$(az account show --query tenantId -o tsv)

az extension add --name containerapp --upgrade
az provider register --namespace Microsoft.App
az provider register --namespace Microsoft.OperationalInsights

# 1. gruppo di risorse, registro delle immagini, ambiente delle Container Apps
az group create -n $RG -l $LUOGO
az acr create -g $RG -n $ACR --sku Basic
az containerapp env create -g $RG -n $AMBIENTE -l $LUOGO

# 2. identità per GitHub Actions (app Entra ID) con credenziale federata solo per questo repository
APP=$(az ad app create --display-name github-deploy-kyros --query appId -o tsv)
az ad sp create --id $APP
for ref in "ref:refs/heads/main" "ref:refs/tags/*"; do
  NOME=$(echo "$ref" | tr -c 'a-zA-Z0-9' '-')
  az ad app federated-credential create --id $APP --parameters "{
    \"name\":\"github$NOME\",\"issuer\":\"https://token.actions.githubusercontent.com\",
    \"subject\":\"repo:$REPO:$ref\",\"audiences\":[\"api://AzureADTokenExchange\"]}"
done
# permessi solo sul gruppo di risorse (contributor + gestione dei permessi per l'identità delle app)
az role assignment create --assignee $APP --role Contributor --scope /subscriptions/$SUB/resourceGroups/$RG
az role assignment create --assignee $APP --role "User Access Administrator" \
  --scope /subscriptions/$SUB/resourceGroups/$RG

# valori da copiare su GitHub
echo "AZURE_CLIENT_ID=$APP"
echo "AZURE_TENANT_ID=$TENANT"
echo "AZURE_SUBSCRIPTION_ID=$SUB"
echo "AZURE_RG=$RG"
echo "AZURE_ACR=$ACR"
echo "AZURE_ENV=$AMBIENTE"
```

> Nota: le credenziali federate con caratteri jolly (`refs/tags/*`) non sono accettate da tutti i tenant. Se il
> comando dà errore, tieni solo quella per `main` e lancia il deploy manualmente dal ramo `main`.

Su GitHub, nel repository: **Settings → Secrets and variables → Actions**
- *Variables* → le sei variabili stampate qui sopra
- *Secrets* → `GROQ_API_KEY` = la chiave Groq (se esiste già per la valutazione dell'agente, va bene quella)

Poi **Actions → Deploy su Azure Container Apps → Run workflow**. Il riepilogo mostra l'URL.

Al primo avvio dopo un periodo di inattività l'app parte da zero repliche: la prima risposta richiede qualche secondo.

## Spegnere tutto dopo la prova

```bash
az group delete -n kyros-rg --yes     # elimina registro, ambiente e app in un colpo solo
```

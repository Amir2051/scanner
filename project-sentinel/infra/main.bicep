param location string = 'eastus'
param containerAppName string = 'sentinel-api'
param envName string = 'sentinel-env'
param cpu int = 1
param memoryGB int = 2
param imageName string
param databaseConnectionString string
param minioEndpoint string
param minioAccessKey string
param jwtSecret string
param ollamaUrl string

resource rg 'Microsoft.Resources/resourceGroups@2022-09-01' = {
  name: 'rg-sentinel'
  location: location
}

resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  resourceGroup: rg.name
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
    }
  }
}

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2022-10-01' = {
  name: 'law-sentinel'
  location: location
  resourceGroup: rg.name
  sku: { name: 'PerGB2018' }
  retentionInDays: 30
}

resource sentinelApp 'Microsoft.App/containerApps@2024-03-01' = {
  name: containerAppName
  location: location
  resourceGroup: rg.name
  properties: {
    managedEnvironmentId: env.id
    configuration: {
      ingress: {
        external: true
        targetPort: 8020
        transport: 'http'
      }
    }
    template: {
      containers: [
        {
          name: 'sentinel'
          image: imageName
          resources: {
            cpu: cpu
            memory: '${memoryGB}Gi'
          }
          env: [
            { name: 'SENTINEL_DATABASE_URI', value: databaseConnectionString }
            { name: 'MINIO_ENDPOINT', value: minioEndpoint }
            { name: 'MINIO_ACCESS_KEY', value: minioAccessKey }
            { name: 'MINIO_BUCKET', value: 'evidence' }
            { name: 'JWT_SECRET_KEY', value: jwtSecret }
            { name: 'OLLAMA_URL', value: ollamaUrl }
          ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: 3
      }
    }
  }
}
